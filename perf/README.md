# Latency benchmark runs

<!-- perf:start -->
Measured with `tests/load/bench.js` (k6) on one Mac, the whole stack in Docker (20 GB VM, CPU only): 12 typed questions in English, Kannada and Hindi, asked one at a time, and two spoken questions. Times inside an answer are reported by the assistant in its final event; k6 times the requests. Each column is one run, oldest first; ✅/❌ compare the p95 with the design target. Times count the questions that finished: one that timed out (a search over its 4 s deadline) is counted under failed, so read the last row with the others. Raw results: `perf/results/`. Regenerate with `python tools/perf_report.py`.

| Measure (median / p95) | Design target | **baseline**<br>2026-12-26 | **row-passages**<br>2026-12-26 | **read-ahead-2**<br>2026-12-26 | **collector-fixed**<br>2026-12-26 | **settled**<br>2026-12-26 | **reranker-tuned**<br>2026-12-26 | **text-only**<br>2026-12-26 |
|---|---|---|---|---|---|---|---|---|
| First words on screen | NFR-AST-PERF-001: p95 < 3 s | 15.7 s / 22.6 s ❌ | 11.3 s / 18.7 s ❌ | 15.9 s / 20.6 s ❌ | 13.9 s / 18.1 s ❌ | 13.7 s / 37.1 s ❌ | 11.6 s / 36.1 s ❌ | 11.1 s / 30.2 s ❌ |
| Full answer | NFR-AST-PERF-002: p95 < 15 s | 25.3 s / 39.4 s ❌ | 15.4 s / 36.4 s ❌ | 24.6 s / 36.5 s ❌ | 20.1 s / 36.0 s ❌ | 21.0 s / 37.2 s ❌ | 18.9 s / 36.1 s ❌ | 13.8 s / 40.0 s ❌ |
| Knowledge search (inside the answer) | Search deadline 4 s (call table) | 3.4 s / 3.8 s ✅ | 2.0 s / 2.6 s ✅ | 3.6 s / 3.6 s ✅ | 2.6 s / 3.8 s ✅ | 2.5 s / 3.4 s ✅ | 2.0 s / 3.4 s ✅ | 1.6 s / 3.6 s ✅ |
| Writing and checking the answer | – | 23.8 s / 35.8 s | 17.5 s / 35.1 s | 21.0 s / 32.7 s | 19.0 s / 33.6 s | 19.0 s / 35.6 s | 17.4 s / 33.0 s | 12.3 s / 37.8 s |
| First spoken part ready, after the answer | AGN-DOC-15 §8: 6 s to first audio | 71.7 s / 88.1 s ❌ | 38.2 s / 77.6 s ❌ | 71.3 s / 75.5 s ❌ | 0.2 s / 67.7 s ❌ | 0.2 s / 0.3 s ✅ | 35.8 s / 98.9 s ❌ | – |
| Spoken question to transcript (5 s clips) | NFR-VOX-PERF-001: 30 s audio < 10 s | 6.7 s / 7.4 s ✅ | – | – | – | – | – | – |
| Answered / refused / failed | – | 8 / 1 / 5 | 5 / 1 / 8 | 3 / 0 / 11 | 8 / 1 / 5 | 5 / 2 / 7 | 6 / 4 / 4 | 10 / 2 / 2 |

- **baseline** (2026-12-26 06:00 UTC, commit `2eb29fc`): Qwen3.5-4B (RC-049); 350-token passages; 600-token passage budget; 192 answer tokens
- **row-passages** (2026-12-26 06:22 UTC, commit `fb990fd`): 200-token passages, one per table row; any-word keyword search; row-name match; crop sections; 800-token passage budget, 256 answer tokens
- **read-ahead-2** (2026-12-26 08:42 UTC, commit `fe0628b`): as row-passages, plus spoken answers rendered at most 2 parts ahead (was the whole answer)
- **collector-fixed** (2026-12-26 08:51 UTC, commit `f71f2de`): as read-ahead-2, plus the OTel collector capped at 1 CPU and discarding traces while Tempo/Loki are off (it had been using ~11 CPUs)
- **settled** (2026-12-26 08:57 UTC, commit `f71f2de`): same code as collector-fixed, started with the voice runtime idle (the collector-fixed run overlapped the start-up pre-recordings)
- **reranker-tuned** (2026-12-26 09:12 UTC, commit `b62cdd0`): as settled, plus rerank 12 candidates (was 20) at 320 tokens (was 512); rows naming the pest or disease asked about always reach the reranker
- **text-only** (2026-12-26 09:21 UTC, commit `b62cdd0`): same code as reranker-tuned; Listen not pressed (AUDIO=0): the Ask pipeline without spoken answers competing for the CPU
<!-- perf:end -->
