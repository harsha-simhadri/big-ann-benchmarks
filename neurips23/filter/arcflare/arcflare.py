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
        self.pca_dim = int(index_params.get("pca_dim", -1))
        self.skip_global_graph = bool(index_params.get("skip_global_graph", False))
        self.n_threads = int(index_params.get("n_threads", 0))
        self.ef = 64
        self.rerank_n = 0
        self.index = None
        self._res = None

    def fit(self, dataset):
        ds = DATASETS[dataset]()
        raw = ds.get_dataset()
        dtype = np.uint8 if raw.dtype == np.uint8 else np.float32
        xb = np.ascontiguousarray(raw, dtype=dtype)
        meta = ds.get_dataset_metadata().tocsr()
        meta.sort_indices()
        self.index = arcflare.Index(
            dimension=int(ds.d),
            metric=self._metric,
            m=self.m,
            ef_construction=self.ef_construction,
            quantization=self.quantization,
            advanced=arcflare.AdvancedConfig(
                pca_dim=self.pca_dim,
                skip_global_graph=self.skip_global_graph,
                n_threads=self.n_threads,
            ),
        )
        self.index.build(xb)
        self.index.build_tags(meta.indptr, meta.indices, int(meta.shape[1]))

    def load_index(self, dataset):
        return False

    def _apply_sc(self, k: int) -> None:
        self.index.set_search_config(
            arcflare.SearchConfig(
                k=int(k),
                ef=self.ef,
                n_threads=self.n_threads,
                advanced=arcflare.AdvancedSearchConfig(rerank_n=self.rerank_n),
            )
        )

    def query(self, X, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        self._apply_sc(int(k))
        self._res = self.index.search_batch(xq, k=int(k), ef=self.ef)

    def filtered_query(self, X, filter, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        self._apply_sc(int(k))
        self._res = self.index.search_batch_tags(
            xq, filter.indptr, filter.indices, k=int(k), ef=self.ef
        )

    def get_results(self):
        return self._res

    def set_query_arguments(self, query_args):
        self.ef = int(query_args.get("ef", 64))
        self.rerank_n = int(query_args.get("rerank_n", 0))

    def __str__(self):
        sg = "_sg1" if self.skip_global_graph else ""
        pca = f"_pca{self.pca_dim}" if self.pca_dim >= 0 else ""
        return f"arcflare_m{self.m}_efc{self.ef_construction}_{self.quantization}{pca}{sg}_ef{self.ef}_rr{self.rerank_n}"
