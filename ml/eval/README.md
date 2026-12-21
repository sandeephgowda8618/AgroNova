# Reranker selection for MDL-03 (RC-014)

`rerank_set.py` holds 30 agricultural queries. Each comes with the passage that answers it and a hard negative on
the same crop, which gives a pool of 32 passages. It also holds 30 support pairs: 15 supported paraphrases and 15
that are contradicted or unrelated. `rerank_set_indic.json` is the same set translated into Hindi, Kannada, Telugu and
Tamil by IndicTrans2 (en→indic, 200M). `eval_reranker.py` reproduces the numbers below:

    PYTHONPATH=ml/eval .venv/bin/python ml/eval/eval_reranker.py bge-reranker-v2-m3 mmarco-mMiniLMv2-L12

The gte model needs transformers ≥ 5, so run it in a separate environment.

## Results (2026-12-21, M4 Pro, fp32 PyTorch unless noted)

### Recall@1, same-language query and pool

| Model | Params | en | hi | kn | te | ta |
|---|---|---|---|---|---|---|
| bge-reranker-v2-m3 (current MDL-03) | 568M | 0.967 | 0.967 | 0.933 | 0.867 | 0.933 |
| mmarco-mMiniLMv2-L12-H384 | 118M | 0.900 | 0.967 | 0.867 | 0.933 | 0.833 |
| mmarco int8 ONNX | — | 0.933 | 0.967 | 0.933 | 0.867 | 0.867 |
| gte-multilingual-reranker-base | 306M | 0.933 | 0.900 | 0.700 | 0.567 | 0.767 |
| **Cascade: mmarco int8 → bge int8 on top 5** | — | **0.967** | **0.967** | **0.900** | **0.867** | **0.933** |

In the cascade, mmarco put the right passage in its top 5 in every case but one (Telugu recall@5 0.967).

### Support check (sentence against passage) and latency

| Model | AUC | Accuracy at 0.5 | Supported min | Unsupported max | Rerank 20×320 (int8 ONNX, 4 threads) |
|---|---|---|---|---|---|
| bge-reranker-v2-m3 | 0.987 | 0.933 | 0.436 | 0.929 | 1,369 ms |
| mmarco | 0.978 | 0.867 | 0.963 | 1.000 (saturated) | 191 ms |
| gte | 0.777 | 0.733 | 0.352 | 0.587 | not measured |

Cascade latency, as configured (30 candidates × 512 tokens through mmarco, then the top max(5, top_k) through
bge): about 0.45 s + 0.35–0.52 s. The old single-stage MDL-03 took 7.2 s for 30 × 512.

## Decision

The decision is the cascade. mmarco is 7× faster and ranks almost as well, but its scores saturate near 1.0. The
assistant's 0.35 relevance gate and the RC-018 support check need calibrated scores, and only bge gives them, so
bge re-scores the shortlist and stays the model behind the Score RPC. gte was ruled out for two reasons: its Indic
ranking is weak (te 0.567), and its support AUC is low (0.777).
