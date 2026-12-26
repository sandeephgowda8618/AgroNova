<div align="center">

# 🌾 AgroNova

**A farming assistant a farmer can talk to in their own language: grounded advice, honest crop diagnosis, mandi
prices with forecasts, and a community of farmers, experts and dealers. Every AI model runs locally.**

[![ci](https://github.com/sandeephgowda8618/AgroNova/actions/workflows/ci.yml/badge.svg)](https://github.com/sandeephgowda8618/AgroNova/actions/workflows/ci.yml)
[![release](https://img.shields.io/badge/platform-2026.12.0-07503f)](CHANGELOG.md)
![services](https://img.shields.io/badge/services-1.0.0-07503f)
![python](https://img.shields.io/badge/Python-3.12-3776ab)
![react](https://img.shields.io/badge/React-TypeScript-61dafb)
![docker](https://img.shields.io/badge/runs%20in-Docker-2496ed)
![languages](https://img.shields.io/badge/languages-en%20·%20hi%20·%20kn%20·%20ta%20·%20te-e8fe85)

<img src="docs/images/home-en.png" alt="AgroNova home screen in English" width="900">

</div>

---

## Contents

- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [AI models](#ai-models)
- [Optimisations and results](#optimisations-and-results)
- [Measured latency](#measured-latency)
- [Data sources](#data-sources)
- [Installation](#installation)
- [Testing and quality gates](#testing-and-quality-gates)
- [CI/CD, releases and versioning](#cicd-releases-and-versioning)
- [What is built well](#what-is-built-well)
- [Known limitations](#known-limitations)
- [Repository layout](#repository-layout)

---

## What it does

| | Feature | How |
|---|---|---|
| 🗣️ | **Ask** | Type or speak a question in English, Hindi, Kannada, Tamil or Telugu. The answer comes only from official agricultural guides (TNAU, ICAR, UAS Bangalore), every sentence carries a numbered source, and the assistant says so when the guides do not cover the question. Follow-ups keep the crop being discussed. Answers can be read aloud. |
| 🍃 | **Diagnose** | Photograph a tomato or maize leaf: a MobileNetV3 classifier names the likely disease with calibrated confidence and the two alternatives, then shows what the guides recommend, the diagnosed disease first. Blurred and non-leaf photos are refused rather than guessed at. |
| 📈 | **Prices** | Daily modal prices from regulated markets (AGMARKNET) for 6 crops at 28 markets, weekly and monthly forecasts chosen per series by backtest, local rainfall, soil and crop statistics beside them, and price alerts. |
| 👥 | **Community** | Ask other farmers; verified experts can mark answers correct. The feed shows the farmer's language first; any post can be translated. Moderation, reports and posting limits. |
| 🏪 | **Dealers** | Licence-verified seed, fertiliser, pesticide and equipment shops on a map, filtered by category and "open now". A farmer can rate a shop only after the dealer has replied to them. |
| 💬 | **Chats** | Direct and group messaging over WebSockets, with voice notes transcribed and messages translated. |
| 👤 | **Profile** | Language, district, farm location (exact location hidden from others by default), crops, expert or dealer verification, account deletion. |

The design follows a set of 23 reference documents in [`docs/reference/`](docs/reference) (AGN-DOC-01 … AGN-DOC-23).
Every deliberate deviation is logged with its reason and evidence in
[`docs/reference-changes.md`](docs/reference-changes.md).

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/ask.png" alt="Ask page answering a wheat irrigation question with sources"><br><b>Ask</b>: an answer from the TNAU wheat guide, every sentence cited; the follow-up keeps the topic and says what the guide does not cover.</td>
    <td width="50%"><img src="docs/images/diagnosis.png" alt="Diagnosis result for tomato early blight"><br><b>Diagnose</b>: tomato early blight at 77 % confidence, the alternatives, and the guide's recommendations as a list.</td>
  </tr>
  <tr>
    <td><img src="docs/images/prices.png" alt="Prices and forecasts list for maize"><br><b>Prices</b>: maize at Karnataka mandis, nearest first, with week-on-week change and a "not updated" flag for stale markets.</td>
    <td><img src="docs/images/price-trend-en.png" alt="Price trend at Shimoga"><br><b>Trend and forecast</b>: a year of weekly prices; a forecast is shown only where the history supports one.</td>
  </tr>
  <tr>
    <td><img src="docs/images/field-conditions-kn.png" alt="Weather and soil card in Kannada"><br><b>Weather and soil</b> (Kannada): rainfall from Open-Meteo, topsoil from ISRIC SoilGrids, national crop statistics.</td>
    <td><img src="docs/images/field-statistics-hi.png" alt="Soil and district statistics in Hindi"><br><b>District statistics and alerts</b> (Hindi): area, production and yield for the market's own district, and a price alert.</td>
  </tr>
  <tr>
    <td><img src="docs/images/community-kn.png" alt="Community feed in Kannada"><br><b>Community</b> (Kannada): the feed in the farmer's language, with an "All languages" filter.</td>
    <td><img src="docs/images/dealers.png" alt="Dealer map near Bommanahalli"><br><b>Dealers</b>: verified shops within 10 km on the map, with categories, opening status and ratings.</td>
  </tr>
  <tr>
    <td><img src="docs/images/home-kn.png" alt="Home screen in Kannada"><br><b>Home</b> in Kannada.</td>
    <td><img src="docs/images/home-hi.png" alt="Home screen in Hindi"><br><b>Home</b> in Hindi.</td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="docs/images/profile.png" alt="Profile page" width="50%"><br><b>Profile</b>: language, district, private farm location and verification.</td>
  </tr>
</table>

## Architecture

Fifteen services, each owning its database, behind one gateway. Services call each other over authenticated gRPC
with deadlines, retries and circuit breakers, and publish events through a transactional outbox to Kafka.

```mermaid
flowchart LR
  subgraph Client
    W["Web app · React + TypeScript + Tailwind<br/>PWA · 5 languages · WCAG 2.1 AA"]
  end
  W -- "HTTPS /api/v1 · WebSocket /ws" --> G["Kong gateway<br/>JWT check · rate limits"]

  subgraph Core["Core services"]
    ID[identity] --- PR[profile] --- ME[media]
    MK[market-data] --- CO[community] --- DL[dealer]
    MS[messaging] --- NO[notification]
  end

  subgraph AI["AI services (all models local, CPU)"]
    AS["assistant<br/>LangGraph workflow"]
    KN["knowledge<br/>hybrid search + rerank"]
    LL["llm-inference → llama.cpp<br/>Qwen3.5-4B"]
    SP["speech-language → STT · MT · TTS runtimes"]
    DI["disease<br/>leaf gate + classifier"]
    FC["forecasting<br/>Chronos-Bolt · ETS · LightGBM"]
  end

  G --> Core
  G --> AS & DI & FC & KN
  AS -- gRPC --> KN & LL & SP & MK & PR & DI
  DI -- gRPC --> KN & SP & ME
  FC -- gRPC --> MK

  subgraph Data["Data and messaging"]
    PG[("PostgreSQL 16<br/>PostGIS · pgvector<br/>one database per service")]
    RD[("Redis<br/>cache · rate limits")]
    KF[("Kafka<br/>outbox events · DLTs")]
    S3[("MinIO<br/>photos · audio · documents")]
  end
  Core & AI --> PG & RD
  Core & AI -. "outbox → events" .-> KF
  ME --> S3

  subgraph Obs["Observability"]
    OT[OpenTelemetry collector] --> TP[Tempo] & LK[Loki]
    PM[Prometheus] --> GF[Grafana · 6 dashboards · 14 alerts]
  end
  Core & AI -.-> OT
```

### How an answer is made

```mermaid
flowchart LR
  Q["Question<br/>typed or spoken"] --> STT["Speech to text<br/>Whisper (en) · IndicConformer (hi kn ta te)"]
  Q --> TR
  STT --> TR["Translate to English<br/>IndicTrans2 + crop glossary"]
  TR --> RW["Rewrite follow-ups<br/>keep the crop and topic"]
  RW --> HS["Hybrid search<br/>BGE-M3 vectors + keywords, RRF"]
  HS --> RR["Rerank<br/>mMiniLM → bge-reranker-v2-m3"]
  RR --> GATE{"relevance ≥ 0.35?"}
  GATE -- no --> NC["'Not in the guides' +<br/>ask the community"]
  GATE -- yes --> LLM["Qwen3.5-4B writes<br/>cited sentences"]
  LLM --> CHK["Sentence checks<br/>citation · support · numbers"]
  CHK --> BACK["Translate back<br/>templates + IndicTrans2"]
  BACK --> TTS["Read aloud<br/>FastSpeech2 (Indic) · Parler (en)"]
```

Every sentence must cite a passage that supports it (support score ≥ 0.5), and every number with a unit must appear
in that passage; sentences that fail are dropped, never shown. Off-topic questions are refused.

## AI models

All models are pinned to a full commit SHA and every file's SHA-256 is verified before it is loaded
([`ml/models.yaml`](ml/models.yaml), [`ml/manifests/`](ml/manifests)).

| Role | Model | Licence | Runs as |
|---|---|---|---|
| Answer generation | [Qwen/Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), GGUF [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) | Apache-2.0 | llama.cpp, Q4_K_M, thinking off |
| Embeddings | [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) | MIT | ONNX, dynamic INT8 |
| Reranking (second stage) | [BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3) | Apache-2.0 | ONNX, dynamic INT8 |
| Reranking (first stage) | [cross-encoder/mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) | Apache-2.0 | ONNX, dynamic INT8 |
| Speech to text, English | [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) ([openai/whisper-small](https://huggingface.co/openai/whisper-small)) | MIT | CTranslate2, INT8 |
| Speech to text, Indic | [ai4bharat/indic-conformer-600m-multilingual](https://huggingface.co/ai4bharat/indic-conformer-600m-multilingual) | MIT | ONNX, dynamic INT8 (CTC) |
| Translation en → Indic | [ai4bharat/indictrans2-en-indic-dist-200M](https://huggingface.co/ai4bharat/indictrans2-en-indic-dist-200M) | MIT | PyTorch, dynamic INT8 linear layers |
| Translation Indic → en | [ai4bharat/indictrans2-indic-en-dist-200M](https://huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M) | MIT | PyTorch, dynamic INT8 linear layers |
| Text to speech, Indic | [smtiitm/Fastspeech2_HS](https://huggingface.co/smtiitm/Fastspeech2_HS) (IIT Madras) | CC BY 4.0 + IITM EULA | FastSpeech2 + HiFi-GAN |
| Text to speech, English | [ai4bharat/indic-parler-tts](https://huggingface.co/ai4bharat/indic-parler-tts) (tokenizer from [google/flan-t5-large](https://huggingface.co/google/flan-t5-large)) | Apache-2.0 | PyTorch + ONNX audio codec |
| Leaf / not-a-leaf gate | [openai/clip-vit-base-patch32](https://huggingface.co/openai/clip-vit-base-patch32) | MIT | ONNX, dynamic INT8 image encoder |
| Leaf disease classifier | MobileNetV3-Large ([timm](https://huggingface.co/timm/mobilenetv3_large_100.ra_in1k)), trained here on [PlantVillage](https://github.com/spMohanty/PlantVillage-Dataset) by [`ml/disease/train.py`](ml/disease/train.py) | Apache-2.0 weights · CC BY-SA 3.0 data | ONNX FP32, 17 MB |
| Price forecasting | [amazon/chronos-bolt-small](https://huggingface.co/amazon/chronos-bolt-small) | Apache-2.0 | PyTorch, batches of ≤ 16, unloaded after each run |

**Leaf classifier, test set:** macro F1 0.993 over 10 classes (tomato and maize), expected calibration error 0.0035
after temperature scaling, p95 latency 21 ms, ONNX output within 2 × 10⁻⁶ of PyTorch.

## Optimisations and results

The whole platform (27 containers and 13 models) runs on one Mac in a 20 GB Docker VM with no GPU. Most of the work
after the first end-to-end run went into making it fit and respond. Each change was measured on its own before it
was adopted, and each is logged with its evidence in [`docs/reference-changes.md`](docs/reference-changes.md).

### Approach

1. **Measure each component alone** (same container, same CPU limits, fixed inputs) before touching the system.
2. **Quantise where accuracy holds:** dynamic INT8 for the encoders, rerankers and translation; check the error rate
   on a fixed evaluation set before and after.
3. **Do less work per request:** shorter passages, fewer rerank candidates, caches and templates in front of models,
   precomputed guidance and pre-recorded audio.
4. **Give memory-hungry models their own containers** with fixed memory caps and CPU sets, so one model cannot starve
   or crash another.
5. **Benchmark the whole Ask path with k6** after each round and keep every run ([`perf/results/`](perf/results)).

### Component results

| Component | Change | Before | After | Log |
|---|---|---|---|---|
| Translation (IndicTrans2) | Thread pool sized to its CPU budget, then dynamic INT8 linear layers | 9.4 s per sentence | **0.25 s** | RC-034 |
| Indic speech recognition | IndicConformer encoder + CTC in dynamic INT8 | real-time factor 0.09, 3.38 GB | **0.04, 1.43 GB**; character error rate within 0.3 points in all 4 languages | RC-036 |
| Voice questions | Language identification runs alongside a speculative transcription | 3.0 s (3 s clip) | **1.3 s** | RC-036 |
| Speech service memory | One 9.6 GB process (killed by the kernel) split into api + STT, MT and TTS runtimes | crashed | **1 / 3 / 4 / 6 GB caps**, stable | RC-036 |
| Indic text to speech | Parler-TTS replaced by FastSpeech2 + HiFi-GAN for hi, kn, ta, te | 12–27 s per sentence | **0.8–1.2 s** | RC-047 |
| Spoken answers | Render at most 2 parts ahead of the listener; collector fix below | first part after 71.7 s (median) | **0.2 s** | RC-050 |
| Leaf gate (CLIP) | Image encoder in dynamic INT8 | 352 MB | **96 MB**, same ~11 ms | RC-041 |
| Knowledge search | 200-token passages, one per table row; rerank 12 candidates × 320 tokens (was 20 × 512) | 2.48 s median | **0.84 s**, same best passage for 10 of 12 questions | RC-050 |
| Retrieval quality | Document title and section scored with each passage; a named crop searches only its guides | 12 of 16 questions cleared the gate | **16 of 16** find the right guide first, **14 of 16** clear the gate | RC-048 |
| Answer model | Qwen3-1.7B → Qwen3.5-4B (Q4_K_M) | mixed passages, wrong citations | complete answers on all 22 fixed questions; 37 tokens/s, 3.1 GB | RC-049 |
| Prompt size | ≤ 4 passages, clipped at sentence ends; last 2 turns of history | ~11 s to first token | **2.4 s** (1.7B model) | RC-037 |
| Telemetry collector | Capped at 1 CPU; discards traces while Tempo and Loki are off | ~11 CPUs | **0.02 %** of a CPU | RC-050 |
| Repeated work | Redis caches for diagnosis guidance (warmed daily), translation memory and templates, pre-recorded fixed messages | every request hit the models | served from cache | RC-040, RC-041 |

### End-to-end (k6, 12 typed + 2 spoken questions, one at a time)

| | First baseline | After optimisation | Change |
|---|---|---|---|
| First words on screen (median) | 15.7 s | **11.1 s** | −29 % |
| Full answer (median) | 25.3 s | **13.8 s** | −45 % |
| Knowledge search (median) | 3.4 s | **1.6 s** | −53 % |
| Questions answered / failed (of 14) | 8 / 5 | **10 / 2** | |

### Tried, measured and not adopted

| Idea | Result | Decision |
|---|---|---|
| Fine-tune Qwen3-1.7B with LoRA on 4,000 grounded Kisan Call Centre examples | 99.6 % correct citations on its own held-out set, but on the live assistant it refused questions the base model answers and copied garbled table text | Not adopted; the tools are kept ([`tools/build_sft.py`](tools/build_sft.py), [`tools/train_lora.py`](tools/train_lora.py)) (RC-044) |
| Agricultural LLMs (KCC-tuned Qwen3-4B, AgriParam, AgriLLM, KisanSLM) | They answer from memory, not from the provided guides | A stronger general model that reads the guides works better (RC-049) |
| Qwen3.5-9B | Killed for lack of memory beside the stack | 4B kept |
| Skip translation and search with BGE-M3's multilingual embeddings | Recall@1 fell from 0.87–0.93 to 0.67–0.77 | Translation stays; the original question is added to the search (RC-042) |
| Whisper greedy decoding (beam 1) | 22 % more word errors for 4 % less time | Beam 5 stays (RC-043) |
| Shorter audio chunks for STT | The models carry no streaming state; splitting lowers accuracy | Not adopted (RC-043) |
| Search on its own CPU cores | Slower (1.7 s) than sharing the LLM's cores (1.0–1.35 s) | Shared cores (RC-050) |
| Static INT8 for the leaf classifier | Risk to accuracy for little gain at 10 ms | FP32 kept (RC-041) |

## Measured latency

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

## Data sources

| Data | Source | Licence | Used for |
|---|---|---|---|
| Mandi prices | [AGMARKNET via data.gov.in](https://www.data.gov.in/) | Government Open Data Licence – India | Prices, forecasts |
| Crop area, production, yield | Directorate of Economics and Statistics, district APY on [data.gov.in](https://www.data.gov.in/) | GODL-India | Crop statistics card |
| Weather (ERA5 history, 16-day forecast) | [Open-Meteo](https://open-meteo.com/) | CC BY 4.0 | Weather card, forecast features |
| Soil | [ISRIC SoilGrids 2.0](https://soilgrids.org/) | CC BY 4.0 | Soil card, forecast features |
| Knowledge base | TNAU and TN Directorate of Agriculture *Crop Production Guides 2020*, ICAR-IIWBR *Wheat Cultivation in India*, UAS Bangalore *Package of Practices* 2025 | Publishers' terms; every answer names the publisher | Ask, diagnosis guidance |
| Leaf images | [PlantVillage](https://github.com/spMohanty/PlantVillage-Dataset) | CC BY-SA 3.0 | Leaf classifier training |
| Speech evaluation | [Google FLEURS](https://huggingface.co/datasets/google/fleurs) | CC BY 4.0 | STT error rates |
| Fine-tuning experiment | Kisan Call Centre question–answer sets | CC0 | RC-044 (not adopted) |

Download scripts: [`tools/data_fetch.py`](tools/data_fetch.py) (prices, weather, soil, statistics) and
[`tools/load_knowledge.py`](tools/load_knowledge.py) (guides). Sources, hashes and terms are recorded in each dataset's
`MANIFEST.json`.

## Installation

### Requirements

| | Minimum | Tested with |
|---|---|---|
| Docker | Docker Desktop or Engine with Compose v2 | Docker Desktop, **20 GB memory, 14 CPUs** |
| Disk | ~35 GB (images ~15 GB, models ~15 GB) | |
| Python | 3.12 | 3.12 |
| Node.js | 24 | 24 |
| Optional | [k6](https://k6.io/) for the benchmark; a [Hugging Face](https://huggingface.co/) account for the gated IndicConformer model | |

The core services need about 4 GB. The AI services need the rest: give Docker at least 16 GB, 20 GB if possible.

### 1. Clone and set up Python

```bash
git clone https://github.com/sandeephgowda8618/AgroNova.git && cd AgroNova
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -r ml/requirements.txt
tools/speech-venv.sh                     # .venv-speech: the speech model runtime, pinned separately
```

### 2. Configure

```bash
cp infrastructure/compose/.env.example infrastructure/compose/.env
echo "AGN_COLLECTOR_CONFIG=collector-dev.yaml" >> infrastructure/compose/.env   # without the observability profile
.venv/bin/python tools/gen_secrets.py    # development signing keys → secrets/ (git-ignored)
```

Optional: put a free [data.gov.in API key](https://www.data.gov.in/) in `AGN_DATAGOV_API_KEY` in that `.env` for daily
price ingestion. Keys stay in this git-ignored file.

### 3. Download the models (~15 GB, once)

```bash
.venv/bin/python tools/download_models.py            # every open model: verified, converted, smoke-tested
hf auth login                                          # accept the IndicConformer terms on Hugging Face first
.venv/bin/python tools/download_models.py --gated    # the gated Indic speech recognition model
```

### 4. Start the stack

```bash
cd infrastructure/compose
docker compose --profile core --profile ai up -d --build      # first build takes a while
docker compose ps                                              # wait until every service is (healthy)
cd ../..
```

Add `--profile observability` for Prometheus (:9090), Grafana (:3000), Tempo and Loki (remove the
`AGN_COLLECTOR_CONFIG` line then).

### 5. Load data

```bash
.venv/bin/python tools/seed_dev.py           # test accounts, synthetic prices and forecasts
.venv/bin/python tools/load_knowledge.py     # the official guides into the knowledge base
.venv/bin/python tools/seed_community.py     # demo community questions in 5 languages
.venv/bin/python tools/seed_dealers.py       # 17 demo dealers around Bengaluru, Kolar and nearby districts
```

Real market data (optional, needs the data.gov.in key):

```bash
.venv/bin/python tools/data_fetch.py all
docker compose -f infrastructure/compose/docker-compose.yml cp datasets/crop_forecasting market-data-service:/datasets/crop_forecasting
docker compose -f infrastructure/compose/docker-compose.yml exec market-data-service python -m app.covariates load /datasets/crop_forecasting
```

### 6. Open the app

```bash
cd frontend && npm ci && npm run dev        # http://localhost:5173 (proxies /api and /ws to the gateway on :8000)
```

| Account | Mobile number | Password | Language |
|---|---|---|---|
| Farmer | +919800000001 | `Krishi-e2e-test-2026` | English |
| Farmer | +919800000002 | `Krishi-e2e-test-2026` | Kannada |
| Farmer | +919800000003 | `Krishi-e2e-test-2026` | Hindi |
| Admin | admin@agronova.local | `Krishi-control-2026` | |

These are local development defaults from `.env.example` and the seed scripts; change them before any shared use.
Mailpit (:8025) shows the e-mails the platform sends; the MinIO console is on :9001.

### Stop and resume

```bash
docker compose -f infrastructure/compose/docker-compose.yml --profile all stop    # keeps all data
docker compose -f infrastructure/compose/docker-compose.yml --profile all start
```

## Testing and quality gates

| Suite | Command | Scope |
|---|---|---|
| Shared library and tools | `.venv/bin/pytest libs tests` | toolkit, release tooling, gateway, migrations |
| Each service | `cd services/<service> && ../../.venv/bin/pytest` | unit and integration tests on real PostgreSQL + PostGIS + pgvector |
| Web unit tests | `cd frontend && npm run test:coverage` | 98 tests; ≥ 85 % line coverage gate on `src/lib` |
| Web journeys, mocked API | `npm run e2e` | 28 journeys at 360 px and desktop, axe WCAG 2.1 AA |
| Web journeys, live stack | `npx playwright test -c playwright.live.config.ts` | 32 journeys with real models, English and Kannada, voice in English and Hindi |
| Failure injection | `AGN_INFRA=1 .venv/bin/pytest tests/chaos` | broker restarts, poison events, LLM, TTS and database outages |
| Latency benchmark | `k6 run -e LABEL=<name> tests/load/bench.js` | stored in `perf/results/`, table via `tools/perf_report.py` |
| Smoke test | `.venv/bin/python tools/smoke.py` | one request per core service through the gateway |

325 test cases from the test plan are traced to their tests ([`docs/traceability.md`](docs/traceability.md)); every
priority-1 case is automated.

## CI/CD, releases and versioning

Every push runs `ci` as five stages. Each box in the GitHub Actions graph is its own job on a fresh runner, and
each service is tested on its own: its own PostgreSQL (PostGIS + pgvector, the same image as Compose), its own
Redis, and only the shared library plus that service's dependencies installed. Every test job writes a pass/fail
table to the run summary.

```mermaid
flowchart LR
  subgraph S1["1 · repository gates"]
    direction TB
    G1["commit title"]
    G2["workflow lint<br/>actionlint + shellcheck"]
    G3["contracts and generated code<br/>schemas · events · routes · gRPC<br/>ruff · locks · traceability<br/>migration rules · API compatibility"]
    G4["secrets and static security<br/>gitleaks · bandit · semgrep"]
    G5["dependency audit<br/>pip-audit on the locks · Trivy · npm audit"]
  end
  subgraph S2["2 · isolated tests"]
    direction TB
    subgraph CORE["8 core services"]
      direction TB
      T1["identity · profile · media · market data<br/>community · dealer · messaging · notification"]
    end
    subgraph AI["6 AI services"]
      direction TB
      T2["assistant · knowledge · LLM inference<br/>speech + language · disease · forecasting"]
    end
    T3["shared library<br/>+ every migration round trip"]
    T4["web client<br/>oxlint · types · unit + coverage"]
  end
  subgraph S3["3 · build and browser"]
    direction TB
    B1["14 service images<br/>(layer cache per service)"]
    B2["browser journeys<br/>360 px + desktop · axe WCAG 2.1 AA"]
  end
  S4["4 · full stack smoke<br/>gateway · Kafka · PostgreSQL<br/>core services from source"]
  S5["5 · required quality gates"]
  G3 --> CORE & AI & T3 & T4
  CORE & AI --> B1
  T4 --> B2
  CORE & T3 --> S4
  S1 & B1 & B2 & S4 --> S5
```

After `ci` passes on main, releases follow:

```mermaid
flowchart LR
  CI["ci green on main"] --> RPR["release: release PR<br/>next versions + changelogs"]
  RPR -- merged --> TAG["tag &lt;component&gt;/vX.Y.Z<br/>GitHub Release"]
  TAG --> PUB["publish: image → SBOM + provenance<br/>cosign keyless signature · Trivy → GHCR"]
  PUB --> PLAT["platform-release (manual)<br/>manifest · compatibility · system test<br/>platform/vYYYY.MM.N"]
  NIGHT["nightly 02:00 IST"] --> N1["failure injection on the real broker"]
  NIGHT --> N2["golden sets · live journeys · k6<br/>(self-hosted runner with the models)"]
```

| Workflow | Trigger | What it does |
|---|---|---|
| [`ci`](.github/workflows/ci.yml) | every pull request and push | the five stages above: 38 jobs, with one per service in stage 2 and one image build per service in stage 3 |
| [`release`](.github/workflows/release.yml) | after `ci` passes on main | keeps a release PR with the next versions; when merged, tags each component, creates its GitHub Release and publishes a signed image with SBOM and provenance to GHCR |
| [`platform-release`](.github/workflows/platform-release.yml) | manual, `YYYY.MM.N` | records every image digest, schema head, contract and model in a manifest, checks every consumed event is still produced, runs the stack from those exact images, tags `platform/vYYYY.MM.N` |
| [`nightly`](.github/workflows/nightly.yml) | 02:00 IST | failure injection on the real broker; AI golden sets, live journeys and k6 on a self-hosted runner that holds the models |

**Versions** (AGN-DOC-21 §4): the platform uses calendar versions (`2026.12.0`); each service and the frontend use
semantic versions from [Conventional Commits](https://www.conventionalcommits.org/) (`feat` → minor, `fix`/`perf` →
patch, `!` → major), tagged `<component>/vX.Y.Z`; APIs carry their major version (`/api/v1`, `agronova.*.v1`,
`*.v1` events); models have their own versions in the registry. `python tools/release.py plan` shows the next version
of every component. History: [`CHANGELOG.md`](CHANGELOG.md) and each component's own changelog.

## What is built well

- **Grounded, honest answers.** Every sentence must cite a passage that supports it, numbers must match the source,
  unsupported sentences are dropped, and "not in the guides" is an answer, not a failure. Diagnosis says "unsure"
  below its calibrated thresholds instead of guessing.
- **Five languages end to end.** Interface, typed and spoken questions, answers, read-aloud audio, community posts and
  notifications in English, Hindi, Kannada, Tamil and Telugu, with an approved glossary so disease names are not
  translated in their everyday sense.
- **Everything local, everything in Docker.** 13 models, CPU only, on one machine; no external AI service is called.
- **Consistent with its design.** Database schemas, event schemas, Kafka topics, gateway routes and gRPC stubs are
  generated from the reference documents, CI fails if they drift, and every deviation is logged with evidence.
- **Reliable messaging.** Transactional outbox, idempotent consumers, dead-letter topics, replay without duplicate
  effects, deadlines, retries and circuit breakers with fallbacks, all exercised by a failure-injection suite.
- **Security in depth.** Ed25519-signed tokens checked at the gateway and in each service, an authorization matrix
  tested per endpoint, rate limits, hash-locked dependencies, model files verified by SHA-256 before loading, and
  gitleaks, bandit, semgrep, pip-audit, npm audit and Trivy in CI.
- **Privacy by default.** Exact farm location hidden from others unless the farmer chooses, account deletion within
  7 days, and no personal data sent to third parties.
- **Observable.** OpenTelemetry traces linked to logs, Prometheus metrics, 6 Grafana dashboards and 14 alerts, each
  with a runbook ([`docs/runbooks.md`](docs/runbooks.md)).
- **Accessible and mobile-first.** Tested at 360 px and on desktop with axe (WCAG 2.1 AA); installable as a PWA.
- **Measured, not guessed.** Each optimisation was measured alone and end to end; rejected ideas are recorded too.
- **Release engineering.** Conventional Commits, generated changelogs, signed images with SBOM and provenance, a
  platform manifest with a compatibility check, and a traceability report for 325 test cases.

## Known limitations

- **Speed on CPU.** First words take about 11 s (median) against the design's 3 s target: the 4B model generates on
  CPU. A GPU, or a smaller model with fine-tuning on the guides' own passages, would close the gap.
- **One machine.** With every model loaded, the 14 CPUs are shared; English read-aloud (Parler) competes with answer
  generation.
- **Field photos.** The leaf classifier was trained on lab photos; accuracy on field photos is lower. Retraining on
  PlantDoc field images is the next step.
- **Translations** of the interface and templates are machine-made and await review by native speakers.
- **Coverage.** The knowledge base covers 6 crops from 8 official documents; the diagnosis model covers tomato and
  maize.
- **Licence.** No licence has been chosen for this repository yet; the models and datasets keep their own licences
  listed above.

## Repository layout

| Path | Contents |
|---|---|
| `services/` | 15 microservices; each has its own database, migrations, tests and `CHANGELOG.md` |
| `libs/agn_common` | Shared toolkit: app factory, errors, auth, outbox, idempotent consumer, gRPC resilience, telemetry |
| `contracts/` | OpenAPI, protobuf, CloudEvents JSON Schemas, call table, authorization matrix (generated and checked) |
| `infrastructure/` | Docker Compose, PostgreSQL image, Kafka topics, Kong, OpenTelemetry, Prometheus, Grafana |
| `frontend/` | React + TypeScript + Tailwind web client (PWA) |
| `ml/` | Model registry and manifests, leaf-classifier training, evaluation sets |
| `tests/` | Release-tooling tests, failure injection (`chaos/`), k6 load and benchmark scripts (`load/`) |
| `tools/` | Generators, release tooling, model and data download, seeding, benchmark report |
| `perf/results/` | Every k6 benchmark run |
| `docs/` | Reference documents, change log (RC-001 …), ADRs, runbooks, traceability, screenshots |

### Generated from the reference set

```bash
python tools/export_schema.py      # AGN-DOC-09 DDL → services/<svc>/migrations/sql/
python tools/export_contracts.py   # event schemas and Kafka topics
python tools/gen_kong.py           # gateway routes
tools/gen_proto.sh                 # gRPC stubs
python tools/export_openapi.py     # OpenAPI per service
python tools/gen_observability.py  # alert rules and dashboards
```

UI strings are written once as `t('key', 'English default')`; `npm run i18n:extract` rebuilds the English catalogue
and `.venv-speech/bin/python tools/translate_ui.py` machine-translates new keys with IndicTrans2.
