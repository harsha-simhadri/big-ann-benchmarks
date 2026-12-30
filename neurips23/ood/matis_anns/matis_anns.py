"""matis_anns.py - matis_anns for big-ann-benchmarks, NeurIPS'23 OOD track.

The method is a shared library with a C interface (libanns.so) and a few programs for the build of the index, taken
as binaries by the Dockerfile; this class calls them. The harness owns the test queries, the timing and the answers:
the class only hands the array of queries to the library and returns the ids.

Constructor arguments (config.yaml):
  version  a label for the name and the index directory
  T        threads of the search
  search   {key: value}             - the search config of the library
  build    [step, ...]              - the build, run by fit() in the index directory, in this order:
                                      {"rows": [first, N, out]}       N rows of query.learn.50M.fbin from row `first`
                                      {"synth": [N, out, sigma]}      N base vectors + noise as training queries (sets without them)
                                      {"anns": {key: value}}          the build of the library with this config
                                      {"refine": {key: value}}        the refinement records of the library
                                      {"tool": [name, arg, ...]}      a program next to the library
                                      {"tool_log": [log, name, arg, ...]}  the same, its output goes to the file
                                      {"cli": [mode, {key: value}]}   the program `anns <mode>` with this config
                                      {"gt": [queries, out, K]}       exact answers of the queries
                                      {"remove": [file, ...]}         temporary files
                                      any step: "skip_if": file       not repeated when the file exists
  learn_dim = 200                   - dimension of the training queries (for the download by rows, below)
  download = {"url": prefix, "files": [name, ...]} - a prebuilt index: load_index() takes the files missing in the
                                      index directory from <prefix>/<name>
  Training queries: the method uses rows of the official query.learn.50M.fbin of Text2Image. When the file is not in
  data/text2image1B, a `rows` step downloads just its rows from LEARN_URL (HTTP Range, 12 GB in all for the
  text2image-10M config). MATIS_ANNS_FORCE_DOWNLOAD=1 (environment) downloads them even when the file is there.
  query-args: stop_recall = R takes the threshold of the early stop for the recall R from the table written during
              the build, so the thresholds always fit the model of this index.
Metric euclidean (the random-xs test set of the CI): the base is rewritten as inner-product vectors of one more
dimension in the index directory, the queries are mapped the same way; meant for small sets only.
Index directory: data/indices/ood/matis_anns/<version>/<dataset>; base.fbin there is a link to the base of the dataset.
"""
import ctypes
import os
import re
import shutil
import subprocess
import time

import numpy as np

from benchmark.datasets import DATASETS
from neurips23.ood.base import BaseOODANN


def _cpu_flags():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("flags"):
                    return set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return set()


def _lib_dir():
    """MATIS_ANNS_DIR, else the build of the Docker image that fits the CPU, else <module>/bin (run.py --nodocker)."""
    here = os.path.dirname(os.path.abspath(__file__))
    wide = {"avx512f", "avx512bw", "avx512dq", "avx512vl", "avx512_vnni"} <= _cpu_flags()
    dirs = [os.environ.get("MATIS_ANNS_DIR")] + (["/home/app/matis_anns_bin/bin512"] if wide else [])
    for d in dirs + ["/home/app/matis_anns_bin/bin", os.path.join(here, "bin")]:
        if d and os.path.exists(os.path.join(d, "libanns.so")):
            print("matis_anns: binaries of %s" % d, flush=True)
            return d
    raise RuntimeError("libanns.so is not found (MATIS_ANNS_DIR, /home/app/matis_anns_bin/bin[512], <module>/bin)")


LEARN_URL = "https://storage.yandexcloud.net/yandex-research/ann-datasets/T2I/query.learn.50M.fbin"


def _fetch(url, out, first=None, last=None, header=b""):
    """Bytes first..last of the URL (the whole file when first is None) -> out, after `header`. A broken connection is
    continued from the byte reached (HTTP Range), up to 50 times."""
    import urllib.request
    tmp, done, t0, tries = out + ".part", 0, time.time(), 0
    with open(tmp, "wb") as f:
        f.write(header)
        while True:
            req = urllib.request.Request(url)
            if first is not None:
                req.add_header("Range", "bytes=%d-%d" % (first + done, last))
            elif done:
                req.add_header("Range", "bytes=%d-" % done)
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    if (first is not None or done) and r.status != 206:
                        raise RuntimeError("matis_anns: %s does not serve byte ranges (HTTP %d)" % (url, r.status))
                    while True:
                        block = r.read(1 << 22)
                        if not block:
                            break
                        f.write(block)
                        done += len(block)
                if first is None or done >= last - first + 1:
                    break
                raise OSError("short answer")
            except OSError as e:
                tries += 1
                if tries > 50:
                    raise RuntimeError("matis_anns: download of %s failed: %s" % (url, e))
                print("matis_anns: download interrupted at %d bytes (%s), continuing" % (done, e), flush=True)
                time.sleep(min(60, 2 * tries))
    if first is not None and done != last - first + 1:
        raise RuntimeError("matis_anns: %s: %d bytes instead of %d" % (url, done, last - first + 1))
    os.replace(tmp, out)
    print("matis_anns: downloaded %s: %.1f MB in %.0f s" % (out, done / 1e6, time.time() - t0), flush=True)


class _Cwd:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.old = os.getcwd()
        os.chdir(self.path)

    def __exit__(self, *a):
        os.chdir(self.old)


class MatisAnns(BaseOODANN):
    def __init__(self, metric, index_params):
        if metric not in ("ip", "euclidean"):
            raise ValueError("matis_anns: inner product or euclidean only")
        self.l2 = metric == "euclidean"  # small test sets only (random-xs of the CI): see _prepare_dir
        self.l2_scale = 1.0
        self.version = index_params["version"]
        self.threads = int(index_params.get("T", 8))
        self.search_cfg = dict(index_params.get("search", {}))
        self.build_steps = list(index_params.get("build", []))
        self.learn_dim = int(index_params.get("learn_dim", 200))  # dimension of query.learn.50M.fbin (for the download by rows)
        self.download = index_params.get("download")  # {"url": prefix, "files": [name, ...]}: a prebuilt index
        self.name = "matis_anns" if self.version == "main" else "matis_anns-" + self.version
        self.qargs = ""
        self.handle = None
        self.bin = _lib_dir()
        lib = ctypes.CDLL(os.path.join(self.bin, "libanns.so"))
        lib.anns_error.restype = ctypes.c_char_p
        lib.anns_build.argtypes = [ctypes.c_char_p]
        lib.anns_refine.argtypes = [ctypes.c_char_p]
        lib.anns_open.argtypes = [ctypes.c_char_p]
        lib.anns_open.restype = ctypes.c_void_p
        lib.anns_set_query.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.anns_query.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        lib.anns_results.argtypes = [ctypes.c_void_p]
        lib.anns_results.restype = ctypes.POINTER(ctypes.c_int32)
        lib.anns_additional.argtypes = [ctypes.c_void_p]
        lib.anns_additional.restype = ctypes.c_char_p
        lib.anns_close.argtypes = [ctypes.c_void_p]
        self.lib = lib

    # ---- files
    def index_dir(self, dataset):
        return os.path.join("data", "indices", "ood", "matis_anns", self.version, DATASETS[dataset]().short_name())

    def _prepare_dir(self, dataset):
        ds = DATASETS[dataset]()
        d = self.index_dir(dataset)
        os.makedirs(d, exist_ok=True)
        link = os.path.join(d, "base.fbin")
        if self.l2:
            # The versions know the inner product only. Euclidean order = inner product order of x' = (x / s, -|x / s|^2 / 2)
            # and q' = (q / s, 1), s = the largest norm of the base. The base is rewritten in memory: small sets only.
            x = np.asarray(ds.get_dataset(), dtype=np.float32)
            self.l2_scale = float(np.sqrt((x.astype(np.float64) ** 2).sum(1).max())) or 1.0
            if not os.path.exists(link):
                x = x / self.l2_scale
                self._write_fbin(link, np.hstack([x, -0.5 * (x * x).sum(1, keepdims=True)]))
            return d
        if os.path.islink(link):
            os.unlink(link)
        os.symlink(os.path.abspath(ds.get_dataset_fn()), link)  # the versions read the base by this name
        return d

    @staticmethod
    def _write_fbin(path, a):
        a = np.ascontiguousarray(a, dtype=np.float32)
        with open(path + ".tmp", "wb") as f:
            np.array(a.shape, dtype=np.uint32).tofile(f)
            a.tofile(f)
        os.replace(path + ".tmp", path)

    def _to_ip(self, q):
        return np.hstack([np.asarray(q, dtype=np.float32) / self.l2_scale, np.ones((len(q), 1), dtype=np.float32)])

    @staticmethod
    def _write_cfg(path, cfg):
        with open(path, "w") as f:
            for k, v in cfg.items():
                f.write("%s = %s\n" % (k, v))

    def _check(self, rc, what):
        if rc != 0:
            raise RuntimeError("matis_anns: %s failed: %s" % (what, self.lib.anns_error().decode()))

    # ---- BaseANN
    def fit(self, dataset):
        d = self._prepare_dir(dataset)
        learn = os.path.abspath(os.path.join("data", "text2image1B", "query.learn.50M.fbin"))
        t_all = time.time()
        root = os.getcwd()
        with _Cwd(d):
            for i, step in enumerate(self.build_steps):
                step = dict(step)
                skip_if = step.pop("skip_if", None)  # a file: the step is not repeated when it exists (to continue a build)
                (kind, arg), = step.items()
                print("matis_anns build step %d: %s %s" % (i + 1, kind, arg), flush=True)
                t0 = time.time()
                if skip_if and os.path.exists(skip_if):
                    print("matis_anns build step %d: %s exists, skipped" % (i + 1, skip_if), flush=True)
                elif kind == "sample":
                    if not os.path.exists(arg[1]):
                        subprocess.check_call([os.path.join(self.bin, "fbin_sample"), learn, str(arg[0]), arg[1]])
                elif kind == "synth":  # [N, output, sigma]: training queries of a set that has none (the test sets of
                    # the CI) = N random base vectors + normal noise of sigma x the standard deviation of a coordinate
                    if not os.path.exists(arg[1]):
                        with _Cwd(root):  # the data paths of the harness are relative to its directory
                            x = np.asarray(DATASETS[dataset]().get_dataset(), dtype=np.float32)
                        rng = np.random.default_rng(1)
                        t = x[rng.integers(0, len(x), int(arg[0]))]
                        t = t + rng.normal(0.0, float(arg[2]) * float(x.std()), t.shape).astype(np.float32)
                        self._write_fbin(arg[1], self._to_ip(t) if self.l2 else t)
                elif kind == "rows":  # [first row, count, output, ids file of a sample to pass over or ""]
                    if not os.path.exists(arg[2]):
                        skip = ["--skip", arg[3]] if len(arg) > 3 and arg[3] else []
                        if os.path.exists(learn) and not (os.environ.get("MATIS_ANNS_FORCE_DOWNLOAD") and not skip):
                            cmd = [os.path.join(self.bin, "fbin_rows"), learn, str(arg[0]), str(arg[1]), arg[2] + ".tmp"]
                            subprocess.check_call(cmd + skip)
                            os.replace(arg[2] + ".tmp", arg[2])
                        elif skip:
                            raise RuntimeError("matis_anns: rows with a sample to pass over need the whole file " + learn)
                        else:  # the file of the training queries is not in data/: only these rows are downloaded
                            row = 4 * self.learn_dim
                            _fetch(LEARN_URL, arg[2], 8 + int(arg[0]) * row, 8 + (int(arg[0]) + int(arg[1])) * row - 1,
                                   np.array([int(arg[1]), self.learn_dim], dtype=np.uint32).tobytes())
                elif kind == "anns":
                    self._write_cfg("build%d.cfg" % i, arg)
                    self._check(self.lib.anns_build(("build%d.cfg" % i).encode()), "anns build")
                elif kind == "refine":
                    self._write_cfg("build%d.cfg" % i, arg)
                    self._check(self.lib.anns_refine(("build%d.cfg" % i).encode()), "anns refine")
                elif kind == "tool":
                    subprocess.check_call([os.path.join(self.bin, arg[0])] + [str(a) for a in arg[1:]])
                elif kind == "tool_log":  # [log file, name, arg, ...]: the output of the tool goes to the file
                    with open(arg[0], "w") as f:
                        subprocess.check_call([os.path.join(self.bin, arg[1])] + [str(a) for a in arg[2:]], stdout=f, stderr=subprocess.STDOUT)
                elif kind == "cli":  # [mode, {key: value}]: `anns <mode> <cfg>` as a separate process
                    self._write_cfg("build%d.cfg" % i, dict(arg[1], threads=self.threads))
                    with open("build%d.log" % i, "w") as f:
                        subprocess.check_call([os.path.join(self.bin, "anns"), arg[0], "build%d.cfg" % i], stdout=f, stderr=subprocess.STDOUT)
                elif kind == "gt":  # [queries .fbin, output .ibin, K]: exact answers by brute force (gtcheck)
                    w = "gt_work"
                    os.makedirs(w, exist_ok=True)
                    for name, target in (("base.fbin", os.path.realpath("base.fbin")), ("query.fbin", os.path.abspath(arg[0]))):
                        if os.path.lexists(os.path.join(w, name)):
                            os.unlink(os.path.join(w, name))
                        os.symlink(target, os.path.join(w, name))
                    with open("build%d.log" % i, "w") as f:
                        subprocess.check_call([os.path.join(self.bin, "gtcheck"), "--k", str(arg[2]), "--threads", str(self.threads)],
                                              cwd=w, stdout=f, stderr=subprocess.STDOUT)
                    os.replace(os.path.join(w, "gt_new.ibin"), arg[1])
                    shutil.rmtree(w)
                elif kind == "remove":  # [file, ...]: temporary files of the build
                    for name in arg:
                        if os.path.exists(name):
                            os.remove(name)
                else:
                    raise ValueError("matis_anns: unknown build step " + kind)
                line = "matis_anns build step %d (%s): %.0f s, %.0f s from the start" % (i + 1, kind, time.time() - t0, time.time() - t_all)
                print(line, flush=True)
                with open("fit_times.log", "a") as f:
                    f.write(line + "\n")
        if not self.load_index(dataset):
            raise RuntimeError("matis_anns: the index is missing after the build")

    def load_index(self, dataset):
        d = self.index_dir(dataset)
        if not os.path.isdir(d) and not self.download:
            return False
        d = self._prepare_dir(dataset)
        self.dir = os.path.abspath(d)
        if self.download:  # a prebuilt index: the files that are missing here are taken from the URL
            for name in self.download["files"]:
                if not os.path.exists(os.path.join(d, name)):
                    _fetch(self.download["url"].rstrip("/") + "/" + name, os.path.join(d, name))
        cfg = dict(self.search_cfg)
        cfg.pop("stop_table", None)
        cfg["threads"] = self.threads
        with _Cwd(d):
            self._write_cfg("search.cfg", cfg)
            self.handle = self.lib.anns_open(b"search.cfg")
            err = self.lib.anns_error().decode()
        if not self.handle:
            if err:
                print("matis_anns: no index loaded: " + err, flush=True)
            return False
        return True

    def _stop_thr(self, recall):
        """The threshold of the stop rule for a recall value: the table that stop_train printed during the build."""
        table = {}
        with open(os.path.join(self.dir, self.search_cfg.get("stop_table", "stop_train.log"))) as f:
            for m in re.finditer(r"recall ([0-9.]+): stop_thr=([0-9.eE+-]+)", f.read()):
                table[round(float(m.group(1)), 4)] = m.group(2)
        if round(float(recall), 4) not in table:
            raise RuntimeError("matis_anns: stop_recall=%s is not in the table of stop_train (%s)" % (recall, sorted(table)))
        return table[round(float(recall), 4)]

    def set_query_arguments(self, query_args):
        query_args = dict(query_args)
        if "stop_recall" in query_args:  # the threshold is taken from the build of this index, not from the config
            query_args["stop_thr"] = self._stop_thr(query_args.pop("stop_recall"))
        self.qargs = " ".join("%s=%s" % (k, v) for k, v in query_args.items())
        self._check(self.lib.anns_set_query(self.handle, self.qargs.encode()), "set_query_arguments")

    def query(self, X, k):
        X = np.ascontiguousarray(self._to_ip(X) if self.l2 else X, dtype=np.float32)
        nq = X.shape[0]
        self._check(self.lib.anns_query(self.handle, X.ctypes.data, nq, k), "query")
        self.res = np.ctypeslib.as_array(self.lib.anns_results(self.handle), shape=(nq, k)).copy()

    def get_additional(self):
        out = {}
        for tok in self.lib.anns_additional(self.handle).decode().split():
            name, value = tok.split("=")
            out[name] = float(value)
        return out

    def done(self):
        if self.handle:
            self.lib.anns_close(self.handle)
            self.handle = None

    def __str__(self):
        return "%s,%s" % (self.name, self.qargs.replace(" ", ","))
