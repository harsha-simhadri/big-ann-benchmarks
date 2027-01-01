import numpy as np
import arcflare

from neurips23.ood.base import BaseOODANN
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


class ArcFlare(BaseOODANN):
    def __init__(self, metric, index_params):
        self._metric = _map_metric(metric)
        self._index_params = index_params
        self.m = int(index_params.get("m", 32))
        self.ef_construction = int(index_params.get("ef_construction", 200))
        self.quantization = index_params.get("quantization", "auto")
        self.alpha = float(index_params.get("alpha", 1.0))
        self.keep_pruned = bool(index_params.get("keep_pruned", False))
        self.emeans_clusters = int(index_params.get("emeans_clusters", 0))
        self.quantized_build = bool(index_params.get("quantized_build", False))
        self.shuffle_order = bool(index_params.get("shuffle_order", False))
        self.refine_passes = int(index_params.get("refine_passes", 0))
        self.refine_alpha = float(index_params.get("refine_alpha", 1.15))
        self.pca_dim = int(index_params.get("pca_dim", -1))
        self.sq4u_layout = str(index_params.get("sq4u_layout", "uniform4b"))
        self.coloc_ram_cap_bytes = int(index_params.get("coloc_ram_cap_bytes", 0))
        self.fp32_rerank = bool(index_params.get("fp32_rerank", False))
        self.n_threads = int(index_params.get("n_threads", 0))
        self.ef = 64
        self.rerank_n = 0
        self.term_eps = -1.0
        self.adaptive_stop = 0.0
        self.index = None
        self._res = None

    def fit(self, dataset):
        ds = DATASETS[dataset]()
        xb = np.ascontiguousarray(ds.get_dataset(), dtype=np.float32)
        self.index = arcflare.Index(
            dimension=int(ds.d),
            metric=self._metric,
            m=self.m,
            ef_construction=self.ef_construction,
            quantization=self.quantization,
            advanced=arcflare.AdvancedConfig(
                alpha=self.alpha,
                keep_pruned=self.keep_pruned,
                emeans_clusters=self.emeans_clusters,
                quantized_build=self.quantized_build,
                shuffle_order=self.shuffle_order,
                refine_passes=self.refine_passes,
                refine_alpha=self.refine_alpha,
                pca_dim=self.pca_dim,
                sq4u_layout=self.sq4u_layout,
                coloc_ram_cap_bytes=self.coloc_ram_cap_bytes,
                fp32_rerank=self.fp32_rerank,
                n_threads=self.n_threads,
            ),
        )
        self.index.build(xb)

    def load_index(self, dataset):
        return False

    def query(self, X, k):
        xq = np.ascontiguousarray(X, dtype=np.float32)
        self.index.set_search_config(
            arcflare.SearchConfig(
                k=int(k),
                ef=self.ef,
                n_threads=self.n_threads,
                advanced=arcflare.AdvancedSearchConfig(
                    rerank_n=self.rerank_n,
                    term_eps=self.term_eps,
                    adaptive_stop=self.adaptive_stop,
                ),
            )
        )
        self._res = self.index.search_batch(xq, k=int(k), ef=self.ef)

    def get_results(self):
        return self._res

    def set_query_arguments(self, query_args):
        self.ef = int(query_args.get("ef", 64))
        self.rerank_n = int(query_args.get("rerank_n", 0))
        self.term_eps = float(query_args.get("term_eps", -1.0))
        self.adaptive_stop = float(query_args.get("adaptive_stop", 0.0))

    def __str__(self):
        alpha_s = f"_a{self.alpha:g}" if self.alpha != 1.0 else ""
        kp = "_kp1" if self.keep_pruned else ""
        qb = "_qb1" if self.quantized_build else ""
        ref = f"_ref{self.refine_passes}" if self.refine_passes > 0 else ""
        em = f"_em{self.emeans_clusters}" if self.emeans_clusters > 0 else ""
        pca = f"_pca{self.pca_dim}" if self.pca_dim >= 0 else ""
        lay = f"_{self.sq4u_layout}" if self.sq4u_layout != "uniform4b" else ""
        coloc = f"_coloc{self.coloc_ram_cap_bytes}" if self.coloc_ram_cap_bytes > 0 else ""
        fp32 = "_fp32" if self.fp32_rerank else ""
        te = f"_te{self.term_eps:g}" if self.term_eps >= 0.0 else ""
        ast = f"_astop{self.adaptive_stop:g}" if self.adaptive_stop > 0.0 else ""
        return f"arcflare_m{self.m}_efc{self.ef_construction}_{self.quantization}{alpha_s}{kp}{qb}{ref}{em}{pca}{lay}{coloc}{fp32}_ef{self.ef}_rr{self.rerank_n}{te}{ast}"
