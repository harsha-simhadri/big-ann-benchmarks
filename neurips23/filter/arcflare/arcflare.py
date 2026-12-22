import numpy as np
import arcflare

from neurips23.filter.base import BaseFilterANN
from benchmark.datasets import DATASETS


def _map_metric(metric: str) -> str:
    m = metric.lower()
    if m in ("euclidean", "l2"):
        return "l2"
    if m in ("ip", "dot", "inner_product"):
        return "ip"
    if m in ("angular", "cosine", "normalized"):
        return "cosine"
    raise ValueError(f"Unsupported metric for ArcFlare: {metric!r}")


class ArcFlare(BaseFilterANN):
    def __init__(self, metric, index_params):
        self._metric = _map_metric(metric)
        self._index_params = index_params
        self.m = int(index_params.get("m", 24))
        self.ef_construction = int(index_params.get("ef_construction", 200))
        self.quantization = index_params.get("quantization", "sq4u")
        self.ef = 64
        self.index = None
        self._postings = []
        self._res = None

    def fit(self, dataset):
        ds = DATASETS[dataset]()
        xb = np.ascontiguousarray(ds.get_dataset(), dtype=np.float32)
        meta = ds.get_dataset_metadata().tocsc()
        meta.sort_indices()
        self._postings = [
            meta.indices[meta.indptr[c] : meta.indptr[c + 1]].astype(np.uint32, copy=False)
            for c in range(meta.shape[1])
        ]
        self.index = arcflare.Index(
            dimension=int(ds.d),
            metric=self._metric,
            m=self.m,
            ef_construction=self.ef_construction,
            quantization=self.quantization,
        )
        self.index.build(xb)

    def load_index(self, dataset):
        return False

    def query(self, X, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        self._res = self.index.search_batch(xq, k=int(k), ef=self.ef)

    def filtered_query(self, X, filter, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        nq = xq.shape[0]
        k = int(k)
        out = np.full((nq, k), -1, dtype=np.int64)
        indptr = filter.indptr
        indices = filter.indices
        postings = self._postings
        for i in range(nq):
            tags = indices[indptr[i] : indptr[i + 1]]
            if len(tags) == 0:
                out[i] = self.index.search(xq[i], k=k, ef=self.ef)
                continue
            cand = postings[int(tags[0])]
            for t in tags[1:]:
                cand = np.intersect1d(cand, postings[int(t)], assume_unique=True)
                if cand.size == 0:
                    break
            if cand.size > 0:
                out[i] = self.index.search(xq[i], ids=cand, k=k, ef=self.ef)
        self._res = out

    def get_results(self):
        return self._res

    def set_query_arguments(self, query_args):
        self.ef = int(query_args.get("ef", 64))

    def __str__(self):
        return f"arcflare_m{self.m}_efc{self.ef_construction}_{self.quantization}_ef{self.ef}"
