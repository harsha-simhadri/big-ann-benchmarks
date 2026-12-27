import numpy as np
import arcflare

from neurips23.streaming.base import BaseStreamingANN


def _map_metric(metric: str) -> str:
    m = metric.lower()
    if m in ("euclidean", "l2"):
        return "l2"
    if m in ("ip", "dot", "inner_product"):
        return "ip"
    if m in ("angular", "cosine", "normalized"):
        return "cosine"
    raise ValueError(f"Unsupported metric for ArcFlare: {metric!r}")


def _parse_rebalance_schedule(raw):
    sched = []
    for item in raw:
        if isinstance(item, dict):
            sched.append((int(item["at"]), int(item.get("m", 0)), int(item.get("ef_construction", 0))))
        elif isinstance(item, (list, tuple)):
            at = int(item[0])
            m = int(item[1]) if len(item) > 1 else 0
            efc = int(item[2]) if len(item) > 2 else 0
            sched.append((at, m, efc))
        else:
            sched.append((int(item), 0, 0))
    sched.sort(key=lambda x: x[0])
    return sched


class ArcFlare(BaseStreamingANN):
    def __init__(self, metric, index_params):
        self._metric = _map_metric(metric)
        self._index_params = index_params
        self.m = int(index_params.get("m", 24))
        self.ef_construction = int(index_params.get("ef_construction", 128))
        self.quantization = index_params.get("quantization", "sq4u")
        self.defer_build = bool(index_params.get("defer_build", False))
        self.n_threads = int(index_params.get("n_threads", 0))
        self.rebalance_schedule = _parse_rebalance_schedule(
            index_params.get("rebalance_at", [1_500_000, 4_500_000])
        )
        self.ef = 64
        self.rerank_n = 64
        self.index = None
        self._built = False
        self._setup_args = None
        self._ext_to_int = {}
        self._int_to_ext = np.empty(0, dtype=np.int64)
        self._n_map = 0
        self._rebalanced = set()
        self._res = None

    def setup(self, dtype, max_pts, ndims) -> None:
        self._setup_args = (dtype, max_pts, ndims)
        self.index = arcflare.Index(
            dimension=int(ndims),
            metric=self._metric,
            m=self.m,
            ef_construction=self.ef_construction,
            quantization=self.quantization,
            advanced=arcflare.AdvancedConfig(
                reorder=False,
                defer_build=self.defer_build,
                n_threads=self.n_threads,
                m0=0,
            ),
        )
        self._built = False
        self._ext_to_int.clear()
        self._int_to_ext = np.empty(max(int(max_pts), 1), dtype=np.int64)
        self._int_to_ext.fill(-1)
        self._n_map = 0
        self._rebalanced.clear()
        self._res = None

    def _ensure_map_cap(self, needed: int) -> None:
        if needed <= self._int_to_ext.shape[0]:
            return
        new_cap = max(needed, self._int_to_ext.shape[0] * 2, 1024)
        buf = np.full(new_cap, -1, dtype=np.int64)
        if self._n_map > 0:
            buf[:self._n_map] = self._int_to_ext[:self._n_map]
        self._int_to_ext = buf

    def insert(self, X, ids) -> None:
        arr = np.ascontiguousarray(X, dtype=np.float32)
        n = arr.shape[0]
        if n == 0:
            return
        ids_arr = np.asarray(ids, dtype=np.int64)
        base_id = self._n_map
        if not self._built:
            self.index.build(arr)
            self._built = True
        else:
            self.index.insert_batch(arr)
        self._ensure_map_cap(base_id + n)
        self._int_to_ext[base_id:base_id + n] = ids_arr
        for offset, eid in enumerate(ids_arr.tolist()):
            self._ext_to_int[eid] = base_id + offset
        self._n_map = base_id + n
        for ms, rb_m, rb_efc in self.rebalance_schedule:
            if ms not in self._rebalanced and self._n_map >= ms:
                self.index.rebalance(rb_m, rb_efc)
                self._rebalanced.add(ms)

    def delete(self, ids) -> None:
        for ext_id in ids:
            eid = int(ext_id)
            iid = self._ext_to_int.pop(eid, None)
            if iid is not None:
                self.index.remove(iid)

    def replace(self, X, ids) -> None:
        self.delete(ids)
        self.insert(X, ids)

    def query(self, X, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        sc = arcflare.SearchConfig(
            k=int(k),
            ef=self.ef,
            n_threads=self.n_threads,
            advanced=arcflare.AdvancedSearchConfig(rerank_n=self.rerank_n),
        )
        raw = self.index.search_batch(xq, config=sc)
        out = np.full(raw.shape, -1, dtype=np.int64)
        valid = (raw >= 0) & (raw < self._n_map)
        out[valid] = self._int_to_ext[raw[valid]]
        self._res = out

    def get_results(self):
        return self._res

    def set_query_arguments(self, query_args):
        if self._built and self._setup_args is not None:
            self.setup(*self._setup_args)
        self.ef = int(query_args.get("ef", 64))
        self.rerank_n = int(query_args.get("rerank_n", self.ef))

    def __str__(self):
        db = "_db1" if self.defer_build else ""
        parts = []
        for ms, rb_m, rb_efc in self.rebalance_schedule:
            lbl = f"{ms // 1000}k"
            if rb_m > 0 or rb_efc > 0:
                lbl += f"m{rb_m}e{rb_efc}"
            parts.append(lbl)
        rb = "_rb" + "-".join(parts) if parts else ""
        return f"arcflare_m{self.m}_efc{self.ef_construction}_{self.quantization}{db}{rb}_ef{self.ef}_rr{self.rerank_n}"
