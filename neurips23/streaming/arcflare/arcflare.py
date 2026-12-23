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


class ArcFlare(BaseStreamingANN):
    def __init__(self, metric, index_params):
        self._metric = _map_metric(metric)
        self._index_params = index_params
        self.m = int(index_params.get("m", 24))
        self.ef_construction = int(index_params.get("ef_construction", 128))
        self.quantization = index_params.get("quantization", "sq4u")
        self.ef = 64
        self.index = None
        self._built = False
        self._ext_to_int = {}
        self._int_to_ext = []
        self._res = None

    def setup(self, dtype, max_pts, ndims) -> None:
        self.index = arcflare.Index(
            dimension=int(ndims),
            metric=self._metric,
            m=self.m,
            ef_construction=self.ef_construction,
            quantization=self.quantization,
            advanced=arcflare.AdvancedConfig(reorder=False),
        )
        self._built = False
        self._ext_to_int.clear()
        self._int_to_ext.clear()

    def insert(self, X, ids) -> None:
        arr = np.ascontiguousarray(X, dtype=np.float32)
        if arr.shape[0] == 0:
            return
        base_id = len(self._int_to_ext)
        if not self._built:
            self.index.build(arr)
            self._built = True
        else:
            self.index.insert_batch(arr)
        for offset, ext_id in enumerate(ids):
            eid = int(ext_id)
            iid = base_id + offset
            self._ext_to_int[eid] = iid
            self._int_to_ext.append(eid)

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
        raw = self.index.search_batch(xq, k=int(k), ef=self.ef)
        out = np.full(raw.shape, -1, dtype=np.int64)
        int_to_ext = self._int_to_ext
        n_map = len(int_to_ext)
        for i in range(raw.shape[0]):
            for j in range(raw.shape[1]):
                iid = int(raw[i, j])
                if 0 <= iid < n_map:
                    out[i, j] = int_to_ext[iid]
        self._res = out

    def get_results(self):
        return self._res

    def set_query_arguments(self, query_args):
        self.ef = int(query_args.get("ef", 64))

    def __str__(self):
        return f"arcflare_m{self.m}_efc{self.ef_construction}_{self.quantization}_ef{self.ef}"
