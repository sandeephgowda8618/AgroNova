# Changelog

## knowledge-service 1.0.0 (2026-12-26)

### Features

- answer from the guides with Qwen3.5-4B (RC-049) (2eb29fc)
- load official knowledge base, fix live retrieval, add district statistics (16b8618)
- optimise speech, LLM and forecasting; add weather, soil and crop data (0a7921d)
- verify model files before loading; security scans in CI (f4f37a4)
- assistant-service (SVC-04) with LangGraph workflow (66f4567)
- speech-language-service (SVC-07); model manifests; build fixes (b13c3d7)
- llm-inference-service (SVC-06) and knowledge-service (SVC-05) (2a8088c)
- default HTTP status for domain error codes (3c8062a)
- add gRPC contracts and authenticated internal calls (67bea45)
- add shared service toolkit (79b9abb)
- generate per-service schemas, event schemas and topic catalogue from the reference set (d896a19)

### Bug fixes

- serve profiles over gRPC and recover channels that reach the wrong server (cc8c57d)
- grounded answers, spoken answers and diagnosis on the real stack (47758bf)
- events publish on a real broker; hash-locked images (93b54ed)
- keep extension tables when migrating down (9b87020)

### Performance

- rerank 12 candidates at 320 tokens, keeping rows that name what was asked (RC-050) (b62cdd0)
- row passages, any-word keyword search and a latency benchmark (RC-049, RC-050) (fb990fd)
