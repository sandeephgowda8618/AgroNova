import sys
from agn_style import *
from registry import SERVICES, MODELS, REJECTED_MODELS, ADR

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused13.pdf"
doc = AGNDoc(OUT, "AGN-DOC-13", "Local AI Model\nIntegration Plan", "1.0", "20 December 2026", "Baseline")
M = lambda s: f"<font name='Mono' size='7.2'>{s}</font>"


def code(txt):
    total = A4[0] - 40*mm
    st = ParagraphStyle("code13", fontName="Mono", fontSize=7, leading=9.2, textColor=INK)
    body = txt.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return KeepTogether([t, SP(6)])


served = {k: v for k, v in MODELS.items() if not k.startswith("MDL-B")}
# memory budget (estimates; measured in §11)
BUDGET = [
    ("macOS, browser, editor", "Host", 6.0),
    ("llama-server + MDL-01 (2 slots × 4k context)", "Host (native, Metal)", MODELS["MDL-01"][5]),
    ("PostgreSQL 16 (shared_buffers 512 MB)", "Docker", 1.0),
    ("Kafka (KRaft, heap 512 MB)", "Docker", 1.0),
    ("Redis 512 MB, MinIO, MLflow", "Docker", 1.2),
    ("Kong gateway", "Docker", 0.3),
    ("11 business services × ~150 MB", "Docker", 1.7),
    ("knowledge-service: MDL-02 + MDL-03", "Docker", MODELS["MDL-02"][5] + MODELS["MDL-03"][5]),
    ("speech-language-service: MDL-04, 04E, 05 resident", "Docker", MODELS["MDL-04"][5] + MODELS["MDL-04E"][5] + MODELS["MDL-05"][5]),
    ("speech-language-service: MDL-06 loaded on demand", "Docker", MODELS["MDL-06"][5]),
    ("disease-service: MDL-07 + MDL-08", "Docker", MODELS["MDL-07"][5] + MODELS["MDL-08"][5]),
    ("forecasting-service: MDL-09 + statistical models", "Docker", MODELS["MDL-09"][5] + 0.6),
    ("Observability (Prometheus, Grafana, collector)", "Docker", 1.2),
]
total = sum(b[2] for b in BUDGET)
docker = sum(b[2] for b in BUDGET if b[1] == "Docker")
tts = MODELS["MDL-06"][5]
MIT = 1.2 + 1.8 + 0.5   # observability off, IndicConformer int8, smaller Kafka/PostgreSQL (table in §8)
resident = total - tts
if total <= 24:
    budget_text = f"With every model resident the plan needs about {total:.1f} GB, within 24 GB with {24 - total:.1f} GB headroom."
else:
    budget_text = (f"With every model resident, including Indic Parler-TTS, the estimate is {total:.1f} GB, which exceeds 24 GB by "
                   f"{total - 24:.1f} GB. Without the on-demand TTS model the resident set is {resident:.1f} GB "
                   f"({24 - resident:.1f} GB headroom). On a 24 GB machine the mitigations below are therefore the default: they save about "
                   f"{MIT:.1f} GB, bringing the total with TTS loaded to {total - MIT:.1f} GB and the Docker share to {docker - MIT:.1f} GB, "
                   f"so Docker Desktop is set to 16 GB on 24 GB machines. On a 48 GB machine everything can stay resident without mitigations.")
    assert total - MIT <= 24 and docker - MIT <= 16

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(served)} served models and 2 baselines with licences, formats and runtimes; local model store and download job; serving contract; memory budget for the M4 Pro; versioning, upgrade and rollback; benchmark plan; ADR-016 to ADR-018"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This plan fixes how every AI model in AgroNova is chosen, licensed, downloaded, stored, versioned, served, "
            "upgraded and rolled back, so that the platform runs entirely on the developer machine without hosted AI APIs "
            "(AP-04, C-03). Model quality targets are owned by AGN-DOC-14 to 17; this document owns the engineering around "
            "the models."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-02 PRD (v1.2)", "Model inventory MDL-01 to 09 and AIQ targets"],
             ["AGN-DOC-05 Microservices Architecture (v1.2)", "Model-serving services SVC-05, 06, 07 (ADR-008)"],
             ["AGN-DOC-06 API and Event Contracts", "gRPC contracts of the model-serving services"],
             ["AGN-DOC-14, 15, 16, 17", "Evaluation of each model family; tuned thresholds"],
             ["AGN-DOC-21 CI/CD, Release and Versioning", "Release of model versions with services"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Principles"),
          T(["ID", "Principle"],
            [["MP-01", "Every model is downloaded once during setup, pinned to an exact Hugging Face commit and verified by SHA-256; at run time services start with HF_HUB_OFFLINE=1 and never reach the internet"],
             ["MP-02", "A model is adopted only after its licence and its training-data terms are recorded and permit commercial use (ADR-018)"],
             ["MP-03", "Each model is loaded only by its owning service (AGN-DOC-05 ADR-008); other services call it through gRPC"],
             ["MP-04", "Prefer safe weight formats (GGUF, safetensors, ONNX, CTranslate2); never load pickled .bin weights from an unpinned or unreviewed repository"],
             ["MP-05", "CPU models are quantised to int8 where evaluation shows no material quality loss (ADR-017)"],
             ["MP-06", "Every served model has a model card, a semantic version, a checksum manifest and a rollback target"],
             ["MP-07", "No model is promoted without passing its evaluation gate (§10) and the latency targets of AGN-DOC-02"]],
            [0.1, 0.9]),
          PageBreak()]

story += [H1("3. Model Inventory"),
          P("Generated from the shared registry; this table supersedes the candidate list in AGN-DOC-02 v1.1. RAM figures "
            "are estimates (parameters × bytes per weight plus runtime overhead) until measured in §11."),
          T(["ID", "Purpose", "Model · parameters", "Licence", "Format · RAM (est.)", "Service · runtime", "Status"],
            [[k, v[0], f"{v[1]}<br/><font size='7' color='#5E6762'>{v[3]:,} M parameters</font>", v[2], f"{v[4]}<br/><font size='7' color='#5E6762'>{v[5]:.1f} GB</font>", f"{v[6]} · {v[7]}", v[8]] for k, v in MODELS.items()],
            [0.08, 0.12, 0.22, 0.1, 0.15, 0.18, 0.15]),
          H2("3.1 Changes from AGN-DOC-02 v1.1"),
          T(["Change", "Reason"],
            [["Speech-to-text split into MDL-04 IndicConformer-600M (hi, kn, te, ta) and MDL-04E Whisper small (en, language identification)",
              "Whisper small without fine-tuning is unusable for Telugu (published fine-tuning cards report baseline WER above 200%); IndicConformer is trained on all 22 scheduled Indian languages under MIT"],
             ["Text-to-speech fixed to Indic Parler-TTS", "MMS-TTS is licensed CC-BY-NC-4.0, which ADR-018 excludes"],
             ["Embedding and reranker fixed to BGE-M3 and bge-reranker-v2-m3", "Permissive licences, 100+ languages, 1024-dimension vectors matching AGN-DOC-09 (resolves OQ-ER-01 pending AGN-DOC-14 recall check)"],
             ["LLM runtime fixed to llama.cpp on the host", "Docker on macOS has no Metal GPU passthrough (ADR-016)"]],
            [0.45, 0.55]),
          H2("3.2 Rejected or deferred"),
          T(["Model", "Decision"], [[k, v] for k, v in REJECTED_MODELS.items()], [0.35, 0.65]),
          PageBreak()]

story += [H1("4. Licence Review"),
          T(["Step", "Rule"],
            [["1", "Read the licence on the model card and in the repository LICENSE file at the pinned commit"],
             ["2", "Identify training data and its terms from the card or paper; a model trained on non-commercial data is treated as non-commercial"],
             ["3", "Record licence, data terms, gated access and attribution text in the manifest (§5) and the model card"],
             ["4", "Reject CC-BY-NC, research-only and unknown licences (ADR-018); \u201clicense: other\u201d requires a written review before use"],
             ["5", "Gated models (accepted terms on Hugging Face) are downloaded with a personal token at setup; the token is never committed and never present at run time"]],
            [0.08, 0.92]),
          T(["Model", "Licence", "Gated", "Attribution required", "Decision"],
            [["Qwen3-1.7B", "Apache-2.0", "No", "Yes (NOTICE)", "Adopt"],
             ["BGE-M3", "MIT", "No", "Yes", "Adopt"],
             ["bge-reranker-v2-m3", "Apache-2.0", "No", "Yes", "Adopt"],
             ["IndicConformer-600M-Multi", "MIT", "Check at download", "Yes", "Adopt, pending WER evaluation"],
             ["Whisper small", "MIT", "No", "Yes", "Adopt for English and language ID"],
             ["IndicTrans2 distilled 200M (both directions)", "MIT", "Yes (official repo)", "Yes", "Adopt"],
             ["Indic Parler-TTS", "Apache-2.0", "Yes", "Yes", "Adopt, pending listening evaluation"],
             ["CLIP ViT-B/32", "MIT", "No", "Yes", "Adopt for leaf gate"],
             ["Chronos-Bolt small", "Apache-2.0", "No", "Yes", "Adopt as challenger"],
             ["Baselines MDL-B1, B2", "other / unstated", "No", "—", "Evaluation only, never served"]],
            [0.3, 0.14, 0.14, 0.17, 0.25]),
          PageBreak()]

story += [H1("5. Local Model Store and Download Job"),
          P("A read-only volume mounted into model-serving containers at /models, and on the host for llama-server. The "
            "download job (make models) is the only writer."),
          code('''/models/
  qwen3-1.7b-q4km/            <- model id (stable, lower-case)
    9f1c2e7/                  <- pinned Hugging Face commit (short hash)
      Qwen3-1.7B-Q4_K_M.gguf
      LICENSE
      MANIFEST.json
    current -> 9f1c2e7         <- symlink switched on promotion (§10)
    previous -> 41ab0d3
  bge-m3/ ...'''),
          code('''MANIFEST.json
{
  "model_id": "qwen3-1.7b-q4km", "version": "1.0.0",
  "source": {"repo": "Qwen/Qwen3-1.7B-GGUF", "revision": "<full commit sha>", "files": ["Qwen3-1.7B-Q4_K_M.gguf"]},
  "sha256": {"Qwen3-1.7B-Q4_K_M.gguf": "<hex>"},
  "licence": "Apache-2.0", "training_data_terms": "see model card", "gated": false,
  "format": "gguf", "quantisation": "Q4_K_M", "downloaded_at": "2026-12-21T10:00:00Z"
}'''),
          T(["Download job step", "Detail"],
            [["Read models.yaml", "Repository file listing id, repo, revision (full commit SHA), allow-patterns, licence, conversion recipe"],
             ["Fetch", "huggingface_hub.snapshot_download(repo, revision=sha, allow_patterns=…) into a staging folder"],
             ["Verify", "Compute SHA-256 of every file; on first download record them, afterwards compare with the committed manifest and fail on mismatch"],
             ["Convert", "Run the recorded conversion (ONNX export with optimum and int8 dynamic quantisation; CTranslate2 conversion; GGUF used as published)"],
             ["Smoke test", "Load the converted model and run one fixed input whose output hash is recorded in the manifest"],
             ["Install", "Move to /models/&lt;id&gt;/&lt;revision&gt;/ and write MANIFEST.json; never overwrite an existing revision"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]

story += [H1("6. Runtimes"),
          T(["Model", "Runtime", "Process placement", "Concurrency"],
            [["MDL-01 Qwen3-1.7B", "llama.cpp llama-server (OpenAI-compatible HTTP), Metal", "Native on the macOS host; llm-inference-service container is a gRPC facade calling host.docker.internal:8081. On Linux and in CI the same server runs CPU-only in a container", "2 parallel slots × 4,096-token context; queue depth 8; extra requests get RESOURCE_EXHAUSTED"],
             ["MDL-02, 03 BGE-M3, reranker", "ONNX Runtime, int8", "knowledge-service container", "Batch up to 16 texts; 2 intra-op threads"],
             ["MDL-04 IndicConformer", "ONNX Runtime (NeMo export); NeMo runtime as fallback if export fails evaluation", "speech-language-service", "1 request at a time per worker; 2 workers"],
             ["MDL-04E Whisper small", "faster-whisper (CTranslate2), int8", "speech-language-service", "Shared worker pool"],
             ["MDL-05 IndicTrans2", "CTranslate2, int8 (en→indic and indic→en; Indic↔Indic pivots via English)", "speech-language-service", "Batch sentences; 2 threads"],
             ["MDL-06 Indic Parler-TTS", "PyTorch + parler-tts, fp32", "speech-language-service, loaded on first request and unloaded after 10 idle minutes", "1 at a time; output cached (agn:speech:tts:*)"],
             ["MDL-07, 08 leaf classifier, gate", "ONNX Runtime", "disease-service worker", "Pool of 2"],
             ["MDL-09 Chronos-Bolt", "chronos-forecasting (PyTorch CPU)", "forecasting-service worker", "Batch series during training runs"]],
            [0.17, 0.23, 0.38, 0.22]),
          H2("6.1 ADR-016 — " + ADR["ADR-016"]),
          T(["Field", "Content"],
            [["Context", "Containers on Docker Desktop for macOS run in a Linux VM without Metal GPU passthrough, so in-container inference falls back to CPU; Docker's own vllm-metal backend runs natively on the host for the same reason."],
             ["Decision", "Run llama-server natively on the Mac with Metal; keep llm-inference-service in Compose as the gRPC boundary (ADR-004, ADR-008) that adapts Generate to the server's HTTP streaming API, enforces queue limits and reports ModelInfo."],
             ["Alternatives", "Ollama on the host (simpler model management, less control over slots and sampling); CPU llama.cpp in a container (portable but several times slower); Podman GPU remoting (extra tooling)."],
             ["Consequences", "One host process to start (make llm); the facade health check fails clearly when it is missing. The same facade works unchanged with a containerised CPU server on Linux."]],
            [0.18, 0.82], bold_first=True, zebra=False),
          PageBreak()]

story += [H1("7. Serving Contract"),
          T(["Aspect", "Rule"],
            [["Interface", "gRPC methods of AGN-DOC-06 §7 only; no HTTP model endpoints exposed to other services"],
             ["Readiness", "Ready only after the model is loaded and a warm-up inference succeeds; liveness independent of model state"],
             ["Model identity", "Every response carries model_version (&lt;model-id&gt;@&lt;semver&gt;), logged with the request and stored with results (turns, diagnoses, forecasts)"],
             ["Deadlines", "Server honours the caller's deadline (AGN-DOC-05 §6.1) and cancels work when it expires"],
             ["Back-pressure", "Bounded queue per model; when full, RESOURCE_EXHAUSTED immediately (callers degrade)"],
             ["Metrics", "Inference latency histogram, queue depth, tokens per second (LLM), batch size, load time, resident memory, errors by type (NFR-PLT-OBS-004)"],
             ["Inputs and outputs", "No user identifiers passed to model servers; text and media references only"]],
            [0.2, 0.8], bold_first=True),
          H1("8. Memory Budget (Apple M4 Pro, 24 GB)"),
          P("The budget assumes the smallest M4 Pro configuration (24 GB unified memory) so that it also holds on 48 GB "
            "machines. Docker Desktop is given 14 GB (16 GB if TTS stays enabled). Figures are planning estimates to be replaced by measurements (§11)."),
          T(["Component", "Where", "GB (est.)"], [[a, b, f"{c:.1f}"] for a, b, c in BUDGET] +
            [["<b>Total (all models resident, TTS loaded)</b>", "", f"<b>{total:.1f}</b>"], ["<b>Total without on-demand TTS</b>", "", f"<b>{resident:.1f}</b>"], ["<b>Docker share (TTS loaded)</b>", "", f"<b>{docker:.1f}</b>"]],
            [0.6, 0.22, 0.18]),
          P(budget_text, "small"),
          T(["Mitigation on a 24 GB machine", "Saves (GB, est.)", "Trade-off"],
            [["Observability profile only during performance and failure tests", "1.2", "No dashboards during normal development"],
             ["IndicConformer int8 instead of fp32 (if WER loss ≤ 1 point, AGN-DOC-15)", "1.8", "Possible small accuracy loss"],
             ["Indic Parler-TTS loaded on demand, unloaded after 10 idle minutes (default)", f"{MODELS['MDL-06'][5]:.1f} while idle", "First spoken answer after idle waits for a cold load (< 30 s target)"],
             ["Single Kafka heap 384 MB and PostgreSQL shared_buffers 256 MB in the ai profile", "0.5", "Lower throughput, adequate locally"]],
            [0.55, 0.15, 0.3]),
          PageBreak()]

story += [H1("9. Versioning"),
          T(["Kind", "Version scheme", "Where recorded"],
            [["Third-party model (pinned download)", "&lt;model-id&gt;@&lt;semver&gt; assigned by AgroNova; patch = same weights, new conversion; minor = new upstream revision; major = different model", "MANIFEST.json, models.yaml, release notes"],
             ["Trained model (MDL-07)", "leaf-classifier@&lt;semver&gt; in the MLflow registry with alias active", "MLflow, model_versions table (AGN-DOC-09)"],
             ["Forecast models (per series)", "MLflow run per training run; published forecasts carry model_version", "MLflow, forecasts table"],
             ["Index built from embeddings", "index_versions row referencing the embedding and reranker versions", "agn_knowledge.index_versions"]],
            [0.25, 0.5, 0.25]),
          H2("9.1 Model card template"),
          T(["Section", "Content"],
            [["Identity", "Model id, version, upstream repo and commit, licence, attribution"],
             ["Intended use", "Task in AgroNova, languages, owning service; out-of-scope uses"],
             ["Data", "Training data summary and terms; for MDL-07 the AGN-DOC-02 §4.2 splits"],
             ["Evaluation", "Metrics and datasets from AGN-DOC-14 to 17, with dates"],
             ["Operational", "Format, quantisation, memory, p50/p95 latency on the reference machine, thresholds (e.g. BR-DIS-003)"],
             ["Limitations", "Known failure modes, languages with lower quality, safety notes"]],
            [0.2, 0.8], bold_first=True),
          H1("10. Upgrade and Rollback"),
          T(["Step", "Action"],
            [["1 Download", "New revision installed beside the current one (§5); nothing changes for running services"],
             ["2 Evaluate", "Run the model family's evaluation suite and the latency benchmark against the new revision"],
             ["3 Gate", "Promote only if the gate below passes; result recorded in the model card"],
             ["4 Promote", "Switch the current symlink (or MLflow alias for MDL-07) and publish the change; services reload (disease workers via the broadcast topic, AGN-DOC-11); others by rolling restart"],
             ["5 Keep", "The two previous revisions stay on disk"],
             ["Rollback", "Switch the symlink or alias back and reload; no download and no rebuild; audited (BR-PLT-002)"]],
            [0.15, 0.85], bold_first=True),
          T(["Model family", "Promotion gate"],
            [["LLM (MDL-01)", "Faithfulness and citation rate not lower than current on the AGN-DOC-14 set; safety set 100% pass; time to first token within NFR-AST-PERF-001"],
             ["Embeddings and reranker (MDL-02, 03)", "Recall@5 not lower than current and ≥ 85% (NFR-AST-AIQ-001); a new embedding model also requires a full re-index (new index_version)"],
             ["Speech and translation (MDL-04 to 06)", "Per-language WER, chrF and listening scores not lower than current (NFR-VOX-AIQ-001)"],
             ["Disease (MDL-07, 08)", "BR-DIS-005"],
             ["Forecasting (MDL-09)", "Selected only per series by backtest (BR-MKT-005); the model version itself is upgraded when its backtest wins are not fewer"]],
            [0.3, 0.7]),
          PageBreak()]

story += [H1("11. Benchmark Plan"),
          P("Benchmarks run on the reference machine with the full Compose profile, using scripts in ml/benchmarks; results "
            "are committed under docs/benchmarks and copied into model cards. No measurement was possible while writing this "
            "document because models could not be downloaded into the documentation environment; the targets below are "
            "acceptance criteria, not results."),
          T(["Model", "Measure", "Input", "Target"],
            [["MDL-01", "Time to first token; tokens/s; RSS", "200-token prompt with 5 passages; 200-token answer", "TTFT p95 < 3 s; full answer p95 < 15 s (NFR-AST-PERF-001, 002)"],
             ["MDL-02", "Embedding throughput", "Batches of 16 chunks of 300 tokens", "≥ 20 chunks/s (re-index of 100,000 chunks < 2 h)"],
             ["MDL-03", "Rerank latency", "Query + 30 passages", "p95 < 600 ms"],
             ["MDL-04 / 04E", "Real-time factor", "30 s audio per language", "Transcription p95 < 10 s (NFR-VOX-PERF-001)"],
             ["MDL-05", "Sentence latency", "25-word sentence", "p95 < 300 ms"],
             ["MDL-06", "Synthesis time; cold load", "40-word answer", "p95 < 8 s warm; cold load < 30 s"],
             ["MDL-07 + 08", "End-to-end diagnosis", "1,600 px JPEG", "p95 < 1.5 s (NFR-DIS-PERF-001)"],
             ["MDL-09", "Zero-shot forecast", "104-week series, 8-week horizon", "< 1 s per series"]],
            [0.13, 0.22, 0.3, 0.35]),
          H1("12. Failure Handling"),
          T(["Failure", "Behaviour"],
            [["Model files missing or checksum mismatch", "Service refuses to become ready; logs the manifest error; the previous revision remains selectable"],
             ["Load or warm-up fails after promotion", "Service keeps the previous revision, reports the mismatch in ModelInfo and raises an alert"],
             ["Out of memory", "Container memory limit kills the process; restart policy brings it back; repeated kills raise an alert and suggest the int8 variant"],
             ["llama-server not running on the host", "llm-inference-service readiness false; assistant falls back to cited sources (NFR-PLT-REL-004)"],
             ["Inference timeout", "Request cancelled at the deadline; caller degrades as in AGN-DOC-05 §6.1"]],
            [0.32, 0.68]),
          H1("13. Security"),
          T(["Risk", "Control"],
            [["Malicious weights (pickle code execution)", "MP-04 safe formats; pinned commits; checksum verification"],
             ["Repositories that need trust_remote_code (IndicTrans2 tokenizer helpers)", "Code reviewed at the pinned commit and vendored; trust_remote_code never set for unpinned revisions"],
             ["Supply-chain change upstream", "Downloads by commit SHA only; a moved tag or rewritten branch cannot change installed files"],
             ["Prompt injection through retrieved documents", "Handled in AGN-DOC-14 (system prompt isolation, citation checking) and AGN-DOC-20"],
             ["Hugging Face token exposure", "Used only by the download job; stored outside the repository; absent from images and run-time environments"]],
            [0.35, 0.65]),
          H1("14. Decisions and Open Questions"),
          T(["ID", "Item", "Status"],
            [["ADR-016", ADR["ADR-016"], "Accepted"], ["ADR-017", ADR["ADR-017"], "Accepted"], ["ADR-018", ADR["ADR-018"], "Accepted"],
             ["OQ-ARC-02", "LLM runtime", "Resolved: llama.cpp (ADR-016)"],
             ["OQ-ER-01", "Embedding dimension", "1024 (BGE-M3); confirmed by recall check in AGN-DOC-14"],
             ["OQ-PRD-03", "Speech model for kn, te, ta", "IndicConformer-600M chosen; WER targets in AGN-DOC-15"],
             ["OQ-MOD-01", "IndicConformer ONNX export quality versus NeMo runtime", "AGN-DOC-15"],
             ["OQ-MOD-02", "Measured memory and latency on the reference machine", "First benchmark run (§11)"]],
            [0.13, 0.57, 0.3])]

if MAIN:
    build(doc, story)
    print("ok", f"budget {total:.1f} GB")
