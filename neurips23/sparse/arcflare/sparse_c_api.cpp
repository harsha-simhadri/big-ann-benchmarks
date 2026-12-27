#include "arcflare/SparseIndex.hpp"
#include <cstdint>

extern "C" {
void* af_sparse_create(uint32_t block_size, float min_weight) {
    ArcFlare::SparseIndexParams p;
    p.block_size = block_size;
    p.min_weight = min_weight;
    return new ArcFlare::SparseIndex(p);
}
void* af_sparse_create_ex(uint32_t block_size, float min_weight, float inv_keep_mass) {
    ArcFlare::SparseIndexParams p;
    p.block_size = block_size;
    p.min_weight = min_weight;
    p.inv_keep_mass = inv_keep_mass;
    return new ArcFlare::SparseIndex(p);
}
void af_sparse_destroy(void* ptr) {
    delete static_cast<ArcFlare::SparseIndex*>(ptr);
}
void af_sparse_build(void* ptr, const uint64_t* offsets, const uint32_t* indices, const float* values, uint32_t n, int n_threads) {
    static_cast<ArcFlare::SparseIndex*>(ptr)->build(offsets, indices, values, n, n_threads);
}
uint32_t af_sparse_search(void* ptr, const uint32_t* q_idx, const float* q_val, uint32_t qlen, uint32_t k,
                          float query_mass_ratio, float heap_relax, uint32_t rerank,
                          uint32_t* out_ids, float* out_scores) {
    ArcFlare::SparseSearchParams sp;
    sp.query_mass_ratio = query_mass_ratio;
    sp.heap_relax = heap_relax;
    sp.rerank = rerank;
    return static_cast<ArcFlare::SparseIndex*>(ptr)->search(q_idx, q_val, qlen, k, sp, out_ids, out_scores);
}
void af_sparse_search_batch(void* ptr, const uint64_t* q_off, const uint32_t* q_idx, const float* q_val, uint32_t nq, uint32_t k,
                            float query_mass_ratio, float heap_relax, uint32_t rerank, int n_threads,
                            uint32_t* out_ids, float* out_scores) {
    ArcFlare::SparseSearchParams sp;
    sp.query_mass_ratio = query_mass_ratio;
    sp.heap_relax = heap_relax;
    sp.rerank = rerank;
    static_cast<ArcFlare::SparseIndex*>(ptr)->searchBatch(q_off, q_idx, q_val, nq, k, sp, n_threads, out_ids, out_scores);
}
uint32_t af_sparse_size(void* ptr) {
    return static_cast<ArcFlare::SparseIndex*>(ptr)->size();
}
}
