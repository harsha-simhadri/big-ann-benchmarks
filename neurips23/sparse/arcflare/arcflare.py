import ctypes
import numpy as np

from neurips23.sparse.base import BaseSparseANN
from benchmark.datasets import DATASETS

_LIB = ctypes.CDLL("/usr/local/lib/libarcflare_sparse.so")
_LIB.af_sparse_create.argtypes = [ctypes.c_uint32, ctypes.c_float]
_LIB.af_sparse_create.restype = ctypes.c_void_p
_LIB.af_sparse_create_ex.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_float]
_LIB.af_sparse_create_ex.restype = ctypes.c_void_p
_LIB.af_sparse_destroy.argtypes = [ctypes.c_void_p]
_LIB.af_sparse_destroy.restype = None
_LIB.af_sparse_build.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_float),
    ctypes.c_uint32,
    ctypes.c_int,
]
_LIB.af_sparse_build.restype = None
_LIB.af_sparse_search_batch.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_float),
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_float,
    ctypes.c_float,
    ctypes.c_uint32,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_float),
]
_LIB.af_sparse_search_batch.restype = None


def _csr_zero_copy(mat):
    ip = mat.indptr
    if ip.dtype == np.uint64 and ip.flags.c_contiguous:
        indptr = ip
    elif ip.dtype == np.int64 and ip.flags.c_contiguous:
        indptr = ip.view(np.uint64)
    else:
        indptr = np.ascontiguousarray(ip, dtype=np.uint64)

    idx = mat.indices
    if idx.dtype == np.uint32 and idx.flags.c_contiguous:
        indices = idx
    elif idx.dtype == np.int32 and idx.flags.c_contiguous:
        indices = idx.view(np.uint32)
    else:
        indices = np.ascontiguousarray(idx, dtype=np.uint32)

    dt = mat.data
    if dt.dtype == np.float32 and dt.flags.c_contiguous:
        data = dt
    else:
        data = np.ascontiguousarray(dt, dtype=np.float32)

    return indptr, indices, data


class ArcFlareSparse(BaseSparseANN):
    def __init__(self, metric, index_params):
        assert metric == "ip"
        self.block_size = int(index_params.get("block_size", 4096))
        self.min_weight = float(index_params.get("min_weight", 0.0))
        self.inv_keep_mass = float(index_params.get("inv_keep_mass", 1.0))
        self.n_threads = int(index_params.get("n_threads", 0))
        self.query_mass_ratio = 1.0
        self.heap_relax = 1.0
        self.rerank = 0
        self._ptr = _LIB.af_sparse_create_ex(
            self.block_size, self.min_weight, self.inv_keep_mass
        )
        self._res = None

    def fit(self, dataset):
        ds = DATASETS[dataset]()
        mat = ds.get_dataset()
        indptr, indices, data = _csr_zero_copy(mat)
        _LIB.af_sparse_build(
            self._ptr,
            indptr.ctypes.data_as(ctypes.POINTER(ctypes.c_uint64)),
            indices.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)),
            data.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            int(mat.shape[0]),
            self.n_threads,
        )

    def load_index(self, dataset):
        return False

    def set_query_arguments(self, query_args):
        self.query_mass_ratio = float(query_args.get("query_mass_ratio", 1.0))
        self.heap_relax = float(query_args.get("heap_relax", 1.0))
        self.rerank = int(query_args.get("rerank", 0))

    def query(self, X, k):
        nq = int(X.shape[0])
        indptr, indices, data = _csr_zero_copy(X)
        out_ids = np.empty((nq, int(k)), dtype=np.uint32)
        out_scores = np.empty((nq, int(k)), dtype=np.float32)
        _LIB.af_sparse_search_batch(
            self._ptr,
            indptr.ctypes.data_as(ctypes.POINTER(ctypes.c_uint64)),
            indices.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)),
            data.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            nq,
            int(k),
            self.query_mass_ratio,
            self.heap_relax,
            self.rerank,
            self.n_threads,
            out_ids.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)),
            out_scores.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        )
        self._res = out_ids.view(np.int32)

    def get_results(self):
        return self._res

    def __str__(self):
        return (
            f"arcflare_sparse_bs{self.block_size}_ikm{self.inv_keep_mass}"
            f"_qmr{self.query_mass_ratio}_hr{self.heap_relax}_rr{self.rerank}"
        )

    def __del__(self):
        if getattr(self, "_ptr", None):
            _LIB.af_sparse_destroy(self._ptr)
            self._ptr = None
