import sys
from agn_style import *
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.platypus import Flowable

OUT = sys.argv[1]
doc = AGNDoc(OUT, "AGN-DOC-01", "Project Blueprint", "1.4", "20 December 2026", "Baseline")


# ---------------- context diagram ----------------
def box(d, x, y, w, h, title, sub=None, fill=GREEN_L, stroke=GREEN, tc=INK, fs=8):
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
    d.add(String(x + w/2, y + h/2 + (3 if sub else -3), title, fontName="Sans-Bold", fontSize=fs, fillColor=tc, textAnchor="middle"))
    if sub:
        d.add(String(x + w/2, y + h/2 - 8, sub, fontName="Sans", fontSize=6.6, fillColor=GREY if tc == INK else tc, textAnchor="middle"))


def arrow(d, x1, y1, x2, y2, label=None, dashed=False):
    ln = Line(x1, y1, x2, y2, strokeColor=GREY, strokeWidth=0.8)
    if dashed: ln.strokeDashArray = [3, 2]
    d.add(ln)
    import math
    a = math.atan2(y2 - y1, x2 - x1); L = 5
    d.add(Polygon([x2, y2, x2 - L*math.cos(a - 0.4), y2 - L*math.sin(a - 0.4), x2 - L*math.cos(a + 0.4), y2 - L*math.sin(a + 0.4)],
                  fillColor=GREY, strokeColor=GREY))
    if label:
        d.add(String((x1 + x2)/2, (y1 + y2)/2 + 3, label, fontName="Sans", fontSize=6.3, fillColor=GREY, textAnchor="middle"))


def context_diagram():
    W, Hh = 495, 300
    d = Drawing(W, Hh)
    # actors
    actors = [("Farmer", "voice / text / images"), ("Agricultural Expert", "verifies answers"),
              ("Dealer", "listings, chats"), ("Moderator", "community safety"), ("Administrator", "users, models, data")]
    y = 250
    for a, s in actors:
        box(d, 0, y, 92, 32, a, s, fill=colors.white, stroke=EARTH)
        arrow(d, 92, y + 16, 140, 150 + (y - 150) * 0.25)
        y -= 50
    # platform
    d.add(Rect(140, 20, 220, 270, rx=6, ry=6, fillColor=colors.HexColor("#F7FAF8"), strokeColor=GREEN, strokeWidth=1.3))
    d.add(String(250, 274, "AgroNova Platform", fontName="Sans-Bold", fontSize=10, fillColor=GREEN, textAnchor="middle"))
    d.add(String(250, 263, "web client · API gateway · microservices", fontName="Sans", fontSize=6.6, fillColor=GREY, textAnchor="middle"))
    mods = ["M1 Agricultural AI Assistant", "M2 Crop Disease Detection", "M3 Market Intelligence & Forecasting",
            "M4 Farmer Community", "M5 Geospatial Dealer Discovery", "M6 In-App Messaging & Notifications",
            "M7 Multilingual Voice", "M0 Identity, Profiles & Platform"]
    yy = 236
    for m in mods:
        box(d, 152, yy, 196, 22, m, fs=7.2)
        yy -= 27
    # externals
    ext = [("AGMARKNET", "public mandi price data", 230, False),
           ("Verified Agri Sources", "ICAR / KVK / state advisories", 160, False),
           ("Hugging Face Hub", "model download (build time only)", 90, True),
           ("Local Model Store", "quantized models on disk", 25, False)]
    for n, s, yv, dashed in ext:
        box(d, 378, yv, 117, 34, n, s, fill=colors.white, stroke=GREY)
        arrow(d, 378, yv + 17, 360, yv + 17, dashed=dashed)
    return d


class Fig(Flowable):
    def __init__(self, d, caption):
        super().__init__(); self.d = d; self.caption = caption
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.d.height + 22
    def draw(self):
        from reportlab.graphics import renderPDF
        renderPDF.draw(self.d, self.canv, (self.aw - self.d.width)/2, 18)
        self.canv.setFont("Sans-It", 8); self.canv.setFillColor(GREY)
        self.canv.drawCentredString(self.aw/2, 2, self.caption)


story = [SP(1)]
story += toc()

# 1 Document control
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["0.1", "20 Dec 2026", "AgroNova Engineering", "Initial draft from Farmer Platform 1.0 review and refactoring discussion"],
             ["1.0", "20 Dec 2026", "AgroNova Engineering", "Baseline: scope corrections applied (no cloud deployment, in-app messaging replaces WhatsApp, microservices, local Hugging Face models, statistical forecasting)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Resolved OQ-01 to OQ-04: Kafka as event broker, Qwen3-1.7B as default LLM, crop/disease and commodity/market scope set by open-data availability, Chronos-Bolt added as forecasting challenger"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Identifier scheme extended with error codes and configuration parameter keys introduced by AGN-DOC-04"],
             ["1.3", "20 Dec 2026", "AgroNova Engineering", "Technology baseline updated with AGN-DOC-05 decisions: Kong gateway (ADR-003), REST edge with internal gRPC (ADR-004), WebSocket hub (ADR-009), APScheduler (ADR-013)"],
             ["1.4", "20 Dec 2026", "AgroNova Engineering", "Model decisions from AGN-DOC-13: llama.cpp native on the macOS host (ADR-016), BGE-M3 and bge-reranker-v2-m3, IndicConformer for Indic speech, Indic Parler-TTS; ONNX/CTranslate2 int8 (ADR-017); commercial-use licences only (ADR-018)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose of this document"),
          P("This blueprint is the master reference for AgroNova. It fixes the problem, scope, users, modules, preliminary "
            "service boundaries, technology baseline, architecture principles and the conventions that every other "
            "reference document must follow. When two documents disagree, this blueprint decides which terminology, "
            "identifier scheme and scope boundary is correct; the blueprint is then revised and the change recorded in the "
            "version history."),
          H2("1.3 Intended audience"),
          T(["Role", "What they take from this document"],
            [["Product owner", "Problem statement, objectives, scope boundaries, user roles"],
             ["Software architect", "Module and service map, principles, technology baseline, constraints"],
             ["Database engineer", "Data ownership per service, naming conventions"],
             ["AI / ML engineer", "Local-model policy, AI quality targets, forecasting scope"],
             ["Backend and frontend developers", "Module responsibilities, API and event naming"],
             ["QA engineer", "Identifier and traceability scheme, quality targets"],
             ["Release engineer", "Versioning, CI/CD and release policy (no deployment)"]],
            [0.28, 0.72], bold_first=True),
          H2("1.4 Relationship to Farmer Platform 1.0"),
          P("AgroNova is a ground-up rebuild. The original repository (github.com/SandeepH2706/farmer-platform) is used only "
            "as a <b>functional reference</b>: it tells us which capabilities farmers were offered. No code, schema or "
            "configuration is carried over by default. Where a 1.0 idea is reused, the relevant design document states it "
            "explicitly."),
          PageBreak()]

# 2 Problem
story += [H1("2. Problem Statement"),
          H2("2.1 Context"),
          P("Small and marginal farmers make high-stakes decisions — what to plant, how to treat a sick crop, when and where "
            "to sell — with fragmented, delayed and often language-inaccessible information. Advice is spread across "
            "extension officers, dealers, neighbours, government portals and social media, with no single place that is "
            "trustworthy, understandable in the farmer's language and usable by voice."),
          H2("2.2 Problems AgroNova addresses"),
          T(["ID", "Problem", "Consequence for the farmer"],
            [["P-01", "Agronomic advice is scattered, generic or unverified", "Wrong inputs, wasted money, unsafe pesticide use"],
             ["P-02", "Crop diseases are identified late or wrongly", "Yield loss; incorrect or excessive chemical treatment"],
             ["P-03", "Mandi prices are hard to read and give no view of the future", "Selling at the wrong time or market"],
             ["P-04", "Most digital tools assume literacy in English", "Large groups of farmers are excluded"],
             ["P-05", "Finding a trustworthy nearby input dealer is word-of-mouth", "Poor-quality inputs, extra travel"],
             ["P-06", "Peer and expert knowledge is lost in informal chats", "Repeated questions, no verified answers"],
             ["P-07", "No direct, recorded channel between farmers, experts and dealers", "Advice and agreements cannot be traced"]],
            [0.08, 0.5, 0.42]),
          H2("2.3 Lessons from Farmer Platform 1.0"),
          P("Version 1.0 covered a broad feature list but several features were demonstrations rather than dependable "
            "systems: AI answers were not grounded in verified sources, disease detection had no evaluation, "
            "\u201creal-time\u201d prices lacked a reliable ingestion pipeline, and testing, observability and versioning were "
            "thin. AgroNova keeps the problem and the feature intent, and rebuilds every feature so that it has a working "
            "implementation, measurable quality and a documented engineering decision."),
          PageBreak()]

# 3 Vision
story += [H1("3. Vision and Objectives"),
          H2("3.1 Vision"),
          P("<b>An agricultural intelligence platform that a farmer can talk to in their own language, which gives grounded "
            "advice, diagnoses crop problems honestly, explains where prices are heading, and connects them with experts, "
            "dealers and other farmers — built with production-grade engineering and running entirely on locally hosted "
            "AI models.</b>"),
          H2("3.2 Objectives"),
          T(["ID", "Objective", "How success is shown"],
            [["O-01", "Grounded, cited agricultural answers", "RAG Recall@5 and faithfulness meet the targets in Section 11"],
             ["O-02", "Honest disease diagnosis", "Macro F1 target met; low-confidence images return \u201cunsure\u201d, never a forced label"],
             ["O-03", "Explainable price and arrival forecasts", "Each forecast model beats a naive baseline in backtests"],
             ["O-04", "Usable without English or typing", "Voice in, voice out in all initial languages"],
             ["O-05", "Recorded communication inside the platform", "Farmer–expert–dealer conversations with delivery and read state"],
             ["O-06", "Independently evolvable services", "Each service versioned, tested and released on its own"],
             ["O-07", "Demonstrable reliability", "Failure-injection tests prove retries, idempotency and graceful degradation"],
             ["O-08", "Defensible engineering", "Every major choice recorded as an ADR with alternatives and evidence"]],
            [0.08, 0.4, 0.52]),
          SP(4),
          Fig(context_diagram(), "Figure 3.1 — System context: actors, platform modules and external sources"),
          PageBreak()]

# 4 Scope
story += [H1("4. Scope"),
          H2("4.1 In scope"),
          T(["Area", "Included"],
            [["Client", "Responsive web application (React, TypeScript) usable on mobile browsers"],
             ["Modules", "M0–M7 as defined in Section 6"],
             ["AI", "Locally hosted models downloaded from Hugging Face: LLM, embeddings, reranker, speech-to-text, translation, text-to-speech, image classifier"],
             ["Data", "PostgreSQL (with PostGIS and pgvector), Redis, message broker, MinIO object storage"],
             ["Engineering", "Microservices, API and event contracts, CI pipelines, semantic versioning, tagged releases, automated testing, observability"],
             ["Runtime", "The complete stack runs on a developer machine through Docker Compose for development, testing and demonstration"]],
            [0.2, 0.8], bold_first=True),
          H2("4.2 Out of scope"),
          T(["Item", "Reason / replacement"],
            [["Cloud or production deployment (Cloud Run, Kubernetes clusters, Terraform)", "Not a goal. Engineering effort goes to CI/CD, release management, versioning and testing. Releases are versioned artefacts, not deployments."],
             ["WhatsApp, SMS or other external messaging channels", "Replaced by in-app messaging (M6) backed by conversation and message tables"],
             ["Hosted third-party LLM APIs", "All inference uses local models, for cost, privacy and offline capability"],
             ["Payments, orders and e-commerce", "Dealers are discovered and contacted, not transacted with"],
             ["Native Android / iOS apps", "Responsive web client covers mobile use"],
             ["IoT sensors, drones, satellite imagery", "Possible future extension; not required by current objectives"],
             ["Demand forecasting without real demand data", "Mandi arrival data is forecast as arrivals; demand models apply only where demand or sales observations exist"]],
            [0.42, 0.58]),
          NOTE("A request that falls outside Section 4.1 must be raised as a scope change. It is added only after this "
               "blueprint is revised, so that downstream documents never assume features the blueprint excludes.", "Scope rule"),
          PageBreak()]

# 5 Stakeholders
story += [H1("5. Stakeholders and User Roles"),
          H2("5.1 Roles"),
          T(["Role", "Description", "Key capabilities"],
            [["Farmer", "Primary user; may have low literacy and limited connectivity", "Ask assistant (voice/text), diagnose crops, view prices and forecasts, set alerts, post in community, find dealers, message experts and dealers"],
             ["Agricultural Expert", "Verified agronomist, KVK staff or experienced advisor", "Answer and verify community posts, reply to farmer messages, flag unsafe advice"],
             ["Dealer", "Verified seller of seeds, fertiliser, pesticide or equipment", "Maintain shop profile and location, respond to farmer messages, receive reviews"],
             ["Moderator", "Trusted community member or staff", "Review reports, hide or restore content, warn or suspend users"],
             ["Administrator", "Platform operator", "Manage users and roles, verify experts and dealers, manage knowledge corpus, register and roll back model versions, monitor ingestion"],
             ["System", "Scheduled and event-driven automation", "Ingest market data, retrain forecasts, index documents, send notifications"]],
            [0.17, 0.33, 0.5], bold_first=True),
          H2("5.2 Representative personas"),
          T(["Persona", "Profile", "Primary need"],
            [["Ramesh", "Paddy and ragi farmer, Mandya; speaks Kannada; basic smartphone", "Speak a question, hear a trusted answer, know whether to sell this week"],
             ["Lakshmi", "Tomato grower, Kolar; reads Kannada and some English", "Identify leaf disease early; ask an expert with a photo"],
             ["Dr. Prakash", "Agronomist at a Krishi Vigyan Kendra", "Answer many farmers efficiently; verify AI and community answers"],
             ["Imran", "Agri-input dealer, Tumakuru", "Be found by nearby farmers and respond to their queries"]],
            [0.15, 0.45, 0.4], bold_first=True),
          PageBreak()]

# 6 Modules
modules = [
    ("M0", "Identity, Profiles and Platform", "Registration, login, roles, farmer profile (location, crops, language), preferences, audit trail.", "SVC-02, SVC-03, SVC-15"),
    ("M1", "Agricultural AI Assistant", "Conversational assistant over a verified agricultural corpus; hybrid retrieval, reranking, LangGraph orchestration, local LLM, source citations, conversation history, safety guardrails.", "SVC-04, SVC-05, SVC-06"),
    ("M2", "Crop Disease Detection", "Leaf image upload, quality checks, classification with confidence thresholds, \u201cunsure\u201d handling, treatment guidance retrieval, diagnosis history, hand-off to an expert conversation.", "SVC-08, SVC-15"),
    ("M3", "Market Intelligence and Forecasting", "Scheduled AGMARKNET ingestion, deduplication, price history, market comparison, price alerts; price forecasting (ARIMA, SARIMA, SARIMAX, Holt-Winters), arrival forecasting, intermittent series (Croston, SBA, TSB), ML and foundation-model challengers (LightGBM, XGBoost, Chronos-Bolt).", "SVC-09, SVC-10"),
    ("M4", "Farmer Community", "Posts, comments, votes, tags, search, pagination, expert-verified answers, reporting and moderation.", "SVC-11"),
    ("M5", "Geospatial Dealer Discovery", "Dealer profiles, categories, PostGIS radius search, distance ranking, reviews and ratings, verification workflow.", "SVC-12"),
    ("M6", "In-App Messaging and Notifications", "One-to-one and group conversations between farmers, experts and dealers; text, image and voice-note messages; delivery and read receipts; real-time delivery; in-app notifications for alerts, replies and verifications.", "SVC-13, SVC-14, SVC-15"),
    ("M7", "Multilingual Voice", "Speech-to-text, language detection, translation, text-to-speech; available to M1, M2 results and M6 voice notes.", "SVC-07"),
]
story += [H1("6. Functional Modules"),
          P("Modules are the functional units of AgroNova. Each module is implemented by one or more services (Section 7). "
            "Module codes are used in every identifier across the documentation set (Section 13)."),
          T(["Code", "Module", "Responsibility", "Services"], [[a, b, c, d] for a, b, c, d in modules],
            [0.07, 0.2, 0.55, 0.18], bold_first=True),
          H2("6.1 Module codes for identifiers"),
          T(["Module", "ID code", "Example"],
            [["M0 Identity, Profiles and Platform", "IDN", "FR-IDN-004"],
             ["M1 Agricultural AI Assistant", "AST", "UC-AST-02"],
             ["M2 Crop Disease Detection", "DIS", "BR-DIS-007"],
             ["M3 Market Intelligence and Forecasting", "MKT", "FR-MKT-012"],
             ["M4 Farmer Community", "COM", "TC-COM-0031"],
             ["M5 Geospatial Dealer Discovery", "DLR", "FR-DLR-003"],
             ["M6 In-App Messaging and Notifications", "MSG", "BR-MSG-002"],
             ["M7 Multilingual Voice", "VOX", "FR-VOX-006"],
             ["Cross-cutting platform concerns", "PLT", "NFR-PLT-PERF-001"]],
            [0.45, 0.2, 0.35]),
          PageBreak()]

# 7 Services
svcs = [
    ("SVC-01", "api-gateway", "Single entry point: routing, authentication check, rate limiting, request IDs", "—"),
    ("SVC-02", "identity-service", "Accounts, credentials, tokens, roles, verification status", "M0"),
    ("SVC-03", "profile-service", "Farmer, expert and dealer profiles, crops, language and location preferences", "M0"),
    ("SVC-04", "assistant-service", "LangGraph orchestration, conversation memory, guardrails, citations", "M1"),
    ("SVC-05", "knowledge-service", "Corpus ingestion, chunking, embeddings, hybrid (BM25 + vector) search, reranking", "M1"),
    ("SVC-06", "llm-inference-service", "Serves the local LLM through an internal API; batching, concurrency limits, model versions", "M1"),
    ("SVC-07", "speech-language-service", "Speech-to-text, language detection, translation, text-to-speech", "M7"),
    ("SVC-08", "disease-service", "Image preprocessing, classifier inference, thresholds, diagnosis history", "M2"),
    ("SVC-09", "market-data-service", "AGMARKNET ingestion, validation, deduplication, price history, alerts evaluation", "M3"),
    ("SVC-10", "forecasting-service", "Model training, backtesting, forecast generation and storage, MLflow tracking", "M3"),
    ("SVC-11", "community-service", "Posts, comments, votes, search, moderation", "M4"),
    ("SVC-12", "dealer-service", "Dealer listings, geospatial search, reviews, verification", "M5"),
    ("SVC-13", "messaging-service", "Conversations, participants, messages, receipts, WebSocket delivery", "M6"),
    ("SVC-14", "notification-service", "In-app notification creation, preferences, fan-out, unread counts", "M6"),
    ("SVC-15", "media-service", "Upload handling, validation, MinIO storage, signed URLs", "M0, M2, M6"),
]
story += [H1("7. Preliminary Service Map"),
          P("The service list below is the <b>starting decomposition</b>. AGN-DOC-05 Microservices Architecture confirms, "
            "merges or splits services and records the reasoning in ADRs. Each service owns its data; no service reads "
            "another service's tables."),
          T(["ID", "Service name", "Responsibility", "Module"], [list(s) for s in svcs], [0.1, 0.25, 0.53, 0.12]),
          SP(4),
          NOTE("Model-heavy services (SVC-05, SVC-06, SVC-07, SVC-08) are separated from business services so that model "
               "upgrades, memory limits and slow inference never block ordinary request handling.", "Design intent"),
          PageBreak()]

# 8 Tech baseline
tech = [
    ["Backend services", "Python 3.12, FastAPI, Pydantic v2", "Decided"],
    ["Frontend", "React, TypeScript, Tailwind CSS", "Decided"],
    ["API gateway", "Kong OSS, DB-less declarative config (ADR-003)", "Decided"],
    ["Synchronous calls", "REST at the edge; gRPC for all internal calls (ADR-004)", "Decided"],
    ["Asynchronous events", "Apache Kafka (KRaft mode, no ZooKeeper)", "Decided"],
    ["Primary database", "PostgreSQL 16, one database per service", "Decided"],
    ["Geospatial", "PostGIS", "Decided"],
    ["Vector search", "pgvector", "Decided"],
    ["ORM and migrations", "SQLAlchemy 2, Alembic", "Decided"],
    ["Cache, rate limits, presence", "Redis", "Decided"],
    ["Object storage", "MinIO (S3-compatible)", "Decided"],
    ["Real-time messaging transport", "WebSockets via hub in messaging-service (ADR-009)", "Decided"],
    ["Job scheduling", "APScheduler with Redis leader lock (ADR-013)", "Decided"],
    ["Local LLM", "Qwen3-1.7B (GGUF, quantized); Qwen3-4B kept as benchmark comparison only", "Decided"],
    ["LLM runtime", "llama.cpp llama-server, native with Metal on the macOS host (ADR-016)", "Decided"],
    ["AI orchestration", "LangGraph", "Decided"],
    ["Embeddings and reranker", "BGE-M3 (1024-d) and bge-reranker-v2-m3, ONNX int8 (ADR-017)", "Decided"],
    ["Speech-to-text", "IndicConformer-600M (hi, kn, te, ta) and Whisper small (en, language ID)", "Candidate"],
    ["Translation", "IndicTrans2 distilled 200M", "Candidate"],
    ["Text-to-speech", "Indic Parler-TTS (MMS-TTS rejected: non-commercial licence, ADR-018)", "Candidate"],
    ["Disease classifier", "AgroNova fine-tuned MobileNetV3 or EfficientNet-B0 from Hugging Face pretrained weights; public Hugging Face plant-disease models used as baselines", "Candidate"],
    ["Time-series foundation model", "Amazon Chronos-Bolt (Hugging Face, Apache-2.0), run locally as a zero-shot challenger", "Candidate"],
    ["Statistical forecasting", "statsmodels / statsforecast: ARIMA, SARIMA, SARIMAX, Holt-Winters, Croston, SBA, TSB", "Decided"],
    ["ML forecasting", "LightGBM, XGBoost", "Candidate"],
    ["Experiment tracking and model registry", "MLflow", "Decided"],
    ["Containers and local runtime", "Docker, Docker Compose", "Decided"],
    ["CI and releases", "GitHub Actions, GitHub Releases, container registry", "Decided"],
    ["Observability", "Prometheus, Grafana, OpenTelemetry, structured JSON logs", "Decided"],
    ["Testing", "Pytest, Pact, Playwright, Locust, Hypothesis", "Decided"],
]
story += [H1("8. Technology Baseline"),
          P("<b>Decided</b> items are fixed for the whole documentation set. <b>Candidate</b> items are the preferred option; "
            "the responsible design document compares alternatives, benchmarks where needed, and records the final "
            "choice in an ADR."),
          T(["Concern", "Technology", "Status"], tech, [0.3, 0.55, 0.15], bold_first=True),
          SP(4),
          T(["Candidate", "Decided in"],
            [["Kafka topic partitions and retention", "AGN-DOC-11 Caching and Event Broker Design"],
             ["Retrieval quality of embeddings and reranker", "AGN-DOC-14 RAG and LangGraph Assistant Design"],
             ["Speech, translation and TTS quality per language", "AGN-DOC-15 Multilingual Voice Pipeline Design"],
             ["Disease classifier", "AGN-DOC-16 Crop Disease Detection Design"],
             ["ML and foundation-model forecasting challengers", "AGN-DOC-17 Market Intelligence and Forecasting Design"]],
            [0.4, 0.6]),
          PageBreak()]

# 9 Principles
pr = [
    ["AP-01", "Database per service", "A service owns its schema. Other services get data through its API or its events, never by direct table access."],
    ["AP-02", "Contracts first", "OpenAPI, gRPC and event schemas are written and reviewed before implementation, and are versioned."],
    ["AP-03", "Asynchronous for slow or bulk work", "Inference on large inputs, ingestion, training, indexing and notification fan-out run through the broker or worker queues."],
    ["AP-04", "Local-first AI", "Every model is downloaded, pinned by version and checksum, and served internally. The platform runs without internet access after setup."],
    ["AP-05", "Honest AI", "AI outputs carry confidence and sources. Below threshold, the system says it is unsure and offers an expert, rather than guessing."],
    ["AP-06", "Idempotent by default", "Every consumer and every write endpoint that can be retried tolerates duplicates (idempotency keys, natural keys, upserts)."],
    ["AP-07", "Fail gracefully", "A failing dependency degrades one capability, not the whole platform (timeouts, circuit breakers, fallbacks)."],
    ["AP-08", "Everything versioned", "Code, APIs, events, database schemas, models and documents carry versions and can be rolled back."],
    ["AP-09", "Observable by design", "Every request carries a correlation ID; services emit structured logs, metrics and traces from day one."],
    ["AP-10", "Secure by default", "Least privilege, validated input, authenticated service-to-service calls, no secrets in code."],
    ["AP-11", "Measured, not claimed", "Performance, accuracy and reliability statements are backed by tests or benchmarks stored in the repository."],
    ["AP-12", "Simplest thing that meets the requirement", "Add a technology only when a requirement in AGN-DOC-02 needs it, and record why in an ADR."],
]
story += [H1("9. Architecture Principles"),
          P("These principles apply to every design document. A design that breaks a principle must say so and justify it in an ADR."),
          T(["ID", "Principle", "Meaning"], pr, [0.08, 0.25, 0.67], bold_first=False),
          PageBreak()]

# 10 Constraints and assumptions
story += [H1("10. Constraints and Assumptions"),
          H2("10.1 Constraints"),
          T(["ID", "Constraint"],
            [["C-01", "No cloud deployment. The full stack must run on a single developer machine with Docker Compose."],
             ["C-02", "Reference development hardware is an Apple M4 Pro MacBook; model choices must fit its memory with the rest of the stack running. Exact memory budget is set in AGN-DOC-13."],
             ["C-03", "No paid or hosted AI APIs; only models with licences that allow this use."],
             ["C-04", "No external messaging providers; all communication happens inside the platform."],
             ["C-05", "Market data comes from publicly available sources; ingestion must respect source terms and rate limits."],
             ["C-06", "Open-source tooling only."]],
            [0.1, 0.9]),
          H2("10.2 Assumptions"),
          T(["ID", "Assumption", "Validated in"],
            [["A-01", "Initial languages are English, Hindi, Kannada, Telugu and Tamil", "AGN-DOC-02, AGN-DOC-15"],
             ["A-02", "Public plant-disease datasets (PlantVillage, open rice and wheat leaf sets) give enough images per class for the chosen crops", "AGN-DOC-02, AGN-DOC-16"],
             ["A-03", "AGMARKNET history is long enough for seasonal models (two or more seasonal cycles per series)", "AGN-DOC-17"],
             ["A-04", "A verified agricultural corpus (ICAR, KVK, state department advisories) can be assembled with permissible use", "AGN-DOC-14"],
             ["A-05", "Quantized small LLMs give acceptable answer quality when grounded by retrieval", "AGN-DOC-13, AGN-DOC-14"],
             ["A-06", "Farmers use the web client on mid-range Android phones over intermittent 4G", "AGN-DOC-02"]],
            [0.08, 0.62, 0.3]),
          PageBreak()]

# 11 Quality targets
story += [H1("11. Quality Targets"),
          P("Initial targets. AGN-DOC-02 turns them into numbered non-functional requirements and AGN-DOC-22 defines how each is measured. "
            "They are targets, not achieved results."),
          T(["Area", "Target"],
            [["Unit and integration test coverage (core services)", "85% or higher"],
             ["Ordinary API latency (p95, local stack)", "Under 200 ms"],
             ["Cached read latency (p95)", "Under 50 ms"],
             ["Load test baseline", "100 concurrent virtual users without errors above 1%"],
             ["Message delivery (online recipient)", "Under 1 s end to end"],
             ["RAG retrieval", "Recall@5 of 85% or higher on a curated question set"],
             ["Assistant answers", "Faithfulness to retrieved sources measured; every factual answer cites a source"],
             ["Disease classification", "Macro F1 of 90% or higher on a held-out set; calibrated \u201cunsure\u201d behaviour"],
             ["Forecasting", "Each production model beats the naive / seasonal-naive baseline on backtests"],
             ["Ingestion", "Zero duplicate records under retry and replay tests"],
             ["Reliability", "Retry, idempotency and fallback behaviour proven by failure-injection tests"],
             ["Security", "No unresolved critical or high vulnerabilities at release"]],
            [0.55, 0.45], bold_first=True),
          PageBreak()]

# 12 Engineering workflow
story += [H1("12. Engineering Workflow Summary"),
          P("Because AgroNova is not deployed, a <b>release</b> means a versioned, tested, reproducible set of artefacts. "
            "AGN-DOC-21 defines the full process; the essentials are fixed here."),
          T(["Topic", "Policy"],
            [["Repository", "Single monorepo: services/, frontend/, ml/, contracts/, infrastructure/ (local Compose and observability), docs/"],
             ["Branching", "Trunk-based: short-lived feature branches merged to main via pull request; release branches only for patching a published version"],
             ["Commits", "Conventional Commits (feat, fix, refactor, test, docs, chore) with service scope, e.g. feat(market-data): add dedupe key"],
             ["Versioning", "Semantic versioning per service, per API (path version), per event schema, per database migration set and per ML model"],
             ["CI gates", "Lint, type check, unit tests, contract tests, integration tests with ephemeral containers, security scans, image build"],
             ["Release artefacts", "Git tag, generated changelog, GitHub Release notes, versioned container images, model cards and model version entries"],
             ["Rollback", "Previous image tags, reversible Alembic migrations, previous model version promoted in the registry; procedures in AGN-DOC-21"],
             ["Defects", "Tracked as GitHub issues with severity and priority; lifecycle defined in AGN-DOC-23"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]

# Risks
story += [H1("13. Risks"),
          T(["ID", "Risk", "Impact", "Mitigation"],
            [["R-01", "Local models exceed memory with all services running", "High", "Quantization, one model per service, lazy loading, benchmark early (AGN-DOC-13)"],
             ["R-02", "Small LLM gives fluent but wrong advice", "High", "Strict grounding, citation checks, refusal on low retrieval scores, expert hand-off"],
             ["R-03", "Disease dataset does not reflect field photos", "High", "Field-style augmentation, out-of-distribution tests, \u201cunsure\u201d class"],
             ["R-04", "Market source changes format or becomes unavailable", "Medium", "Schema validation, raw-data archive, ingestion alerts, replay"],
             ["R-05", "Microservice complexity slows delivery", "Medium", "Shared service template, contracts first, Compose profiles to run subsets"],
             ["R-06", "Translation or TTS quality poor for some languages", "Medium", "Per-language evaluation; text fallback; language support flags"],
             ["R-07", "Model or dataset licence restricts use", "Medium", "Licence review recorded in the model inventory before adoption"],
             ["R-08", "Documents drift from each other", "Medium", "Conventions in Section 14, traceability IDs, blueprint as tie-breaker"]],
            [0.08, 0.37, 0.1, 0.45]),
          PageBreak()]

# 14 Documentation set and conventions
docs = [
    ("01", "Project Blueprint", "Foundation"), ("02", "Product Requirements Document", "Foundation"),
    ("03", "Use Case Model", "Foundation"), ("04", "Business Rules Catalogue", "Foundation"),
    ("05", "Microservices Architecture", "Architecture"), ("06", "API and Event Contracts", "Architecture"),
    ("07", "Sequence and State Diagrams", "Architecture"), ("08", "Conceptual ER Diagram", "Data"),
    ("09", "Relational Database Design", "Data"), ("10", "SQL Query Catalogue", "Data"),
    ("11", "Caching and Event Broker Design", "Data"), ("12", "In-App Messaging and Notifications Design", "Feature"),
    ("13", "Local AI Model Integration Plan", "Feature"), ("14", "RAG and LangGraph Assistant Design", "Feature"),
    ("15", "Multilingual Voice Pipeline Design", "Feature"), ("16", "Crop Disease Detection Design", "Feature"),
    ("17", "Market Intelligence and Forecasting Design", "Feature"), ("18", "Transaction and Consistency Design", "Quality"),
    ("19", "Fault Tolerance and Observability Design", "Quality"), ("20", "Security and Authorization Design", "Quality"),
    ("21", "CI/CD, Release and Versioning Strategy", "Quality"), ("22", "Testing and Evaluation Plan", "Quality"),
    ("23", "QA Test Scenarios and Defect Management", "Quality"),
]
story += [H1("14. Documentation Set and Conventions"),
          H2("14.1 Reference documents"),
          T(["Doc ID", "Title", "File name"],
            [[f"AGN-DOC-{n}", t, "AgroNova_" + t.replace("/", "").replace(",", "").replace(" ", "_") + ".pdf"] for n, t, g in docs],
            [0.13, 0.29, 0.58]),
          H2("14.2 Identifier scheme"),
          T(["Artefact", "Format", "Example", "Defined in"],
            [["Objective", "O-nn", "O-03", "AGN-DOC-01"],
             ["Functional requirement", "FR-&lt;MOD&gt;-nnn", "FR-MKT-012", "AGN-DOC-02"],
             ["Non-functional requirement", "NFR-&lt;MOD&gt;-&lt;CAT&gt;-nnn", "NFR-PLT-PERF-001", "AGN-DOC-02"],
             ["Use case", "UC-&lt;MOD&gt;-nn", "UC-DIS-03", "AGN-DOC-03"],
             ["Business rule", "BR-&lt;MOD&gt;-nnn", "BR-MSG-004", "AGN-DOC-04"],
             ["Service", "SVC-nn", "SVC-09", "AGN-DOC-01 / 05"],
             ["Architecture decision", "ADR-nnn", "ADR-007", "AGN-DOC-05 onward"],
             ["API endpoint", "API-&lt;SVC&gt;-nnn", "API-09-004", "AGN-DOC-06"],
             ["Event", "&lt;domain&gt;.&lt;entity&gt;.&lt;past-verb&gt;.v&lt;n&gt;", "market.price.ingested.v1", "AGN-DOC-06"],
             ["Query", "Q-&lt;MOD&gt;-nnn", "Q-DLR-002", "AGN-DOC-10"],
             ["Model", "MDL-nn", "MDL-03", "AGN-DOC-13"],
             ["Failure mode", "FM-&lt;SVC&gt;-nn", "FM-06-02", "AGN-DOC-19"],
             ["Threat", "TH-nn", "TH-05", "AGN-DOC-20"],
             ["Test case", "TC-&lt;MOD&gt;-nnnn", "TC-COM-0031", "AGN-DOC-23"],
             ["Defect", "DEF-nnnn", "DEF-0042", "AGN-DOC-23"],
             ["Risk", "R-nn", "R-04", "AGN-DOC-01"],
             ["Error code", "&lt;MOD&gt;_&lt;REASON&gt;", "MSG_NOT_PERMITTED", "AGN-DOC-04 / 06"],
             ["Configuration parameter", "&lt;module&gt;.&lt;area&gt;.&lt;name&gt;", "dlr.radius.default", "AGN-DOC-04"]],
            [0.25, 0.3, 0.22, 0.23]),
          P("NFR categories: PERF (performance), SCAL (scalability), REL (reliability), SEC (security), USE (usability and "
            "accessibility), MNT (maintainability), AIQ (AI and ML quality), OBS (observability)."),
          H2("14.3 Traceability chain"),
          P("Objective (O) → Functional requirement (FR) / Non-functional requirement (NFR) → Use case (UC) and Business rule (BR) "
            "→ Service (SVC), API and Event → Table and Query → Test case (TC) → Defect (DEF). Every FR must be covered by at "
            "least one TC; AGN-DOC-23 holds the full matrix."),
          H2("14.4 Naming conventions"),
          T(["Item", "Convention", "Example"],
            [["Service", "kebab-case, suffix -service", "market-data-service"],
             ["Python package", "snake_case", "market_data"],
             ["Database", "agn_&lt;service&gt;", "agn_market_data"],
             ["Table", "snake_case, plural", "price_observations"],
             ["Column", "snake_case; timestamps end in _at, foreign IDs end in _id", "created_at, dealer_id"],
             ["Primary keys", "UUID v7 named id", "id UUID"],
             ["REST path", "/api/v&lt;n&gt;/&lt;plural-resource&gt;", "/api/v1/conversations/{id}/messages"],
             ["Redis key", "agn:&lt;service&gt;:&lt;entity&gt;:&lt;id&gt;", "agn:market:latest:onion:KA-mysuru"],
             ["Container image", "agronova/&lt;service&gt;:&lt;semver&gt;", "agronova/disease-service:1.4.2"],
             ["Git tag", "&lt;service&gt;-v&lt;semver&gt; (platform: v&lt;semver&gt;)", "messaging-service-v0.3.0"],
             ["Model version", "&lt;model-name&gt;@&lt;semver&gt;", "leaf-classifier@1.1.0"]],
            [0.2, 0.45, 0.35]),
          H2("14.5 Diagram notation"),
          T(["Diagram type", "Notation"],
            [["Context, container and component", "C4 model"],
             ["Use cases, sequences, states, activities", "UML 2.5"],
             ["Conceptual and logical data models", "Crow's foot ER"],
             ["Pipelines (data, ML, CI)", "Left-to-right flow diagrams with numbered stages"]],
            [0.4, 0.6]),
          H2("14.6 Document versioning and structure"),
          P("Versions 0.x are drafts; 1.0 is the first baseline; a minor increment (1.1) adds or clarifies content without "
            "changing existing identifiers; a major increment (2.0) changes scope or renumbers identifiers. Every document "
            "follows the same skeleton: cover, contents, Document Control (version history, purpose, related documents), "
            "body sections, and a closing section listing open questions and decisions taken."),
          H2("14.7 Terminology rules"),
          T(["Term", "Use it for", "Do not confuse with"],
            [["Arrival", "Quantity of a commodity reaching a mandi", "Demand"],
             ["Demand", "Quantity requested or sold, from order or sales data", "Arrival"],
             ["Diagnosis", "A disease classification result with confidence", "Treatment advice"],
             ["Conversation", "A messaging thread between platform users (M6)", "Assistant session (M1)"],
             ["Assistant session", "A dialogue between a user and the AI assistant", "Conversation"],
             ["Release", "A tagged, versioned set of artefacts", "Deployment (out of scope)"],
             ["Verified", "Status set by an administrator after a documented check", "Rated highly by users"]],
            [0.2, 0.45, 0.35], bold_first=True),
          PageBreak()]

# 15 Glossary
gl = [["ADR", "Architecture Decision Record: a short record of a decision, its context, alternatives and consequences"],
      ["AGMARKNET", "Government of India portal publishing agricultural market prices and arrivals"],
      ["ARIMA / SARIMA / SARIMAX", "Autoregressive integrated moving average models; S adds seasonality, X adds external variables"],
      ["BM25", "Keyword relevance ranking function used for lexical search"],
      ["Chronos-Bolt", "Pretrained time-series foundation model from Amazon, published on Hugging Face, used for zero-shot forecasts"],
      ["Croston / SBA / TSB", "Forecasting methods for intermittent demand (many zero periods)"],
      ["GGUF", "File format for quantized LLM weights used by llama.cpp and Ollama"],
      ["Holt-Winters", "Exponential smoothing with level, trend and seasonal components"],
      ["Idempotency", "Property that repeating an operation has the same effect as doing it once"],
      ["KVK", "Krishi Vigyan Kendra, a farm science centre"],
      ["LangGraph", "Framework for building stateful, graph-structured LLM workflows"],
      ["Mandi", "Regulated agricultural produce market"],
      ["MLflow", "Tool for experiment tracking and model registry"],
      ["Outbox pattern", "Writing events to a table in the same transaction as data changes, then publishing them"],
      ["PostGIS", "Geospatial extension for PostgreSQL"],
      ["pgvector", "Vector similarity search extension for PostgreSQL"],
      ["Quantization", "Reducing model weight precision to cut memory and speed up inference"],
      ["RAG", "Retrieval-augmented generation: answering with an LLM grounded in retrieved documents"],
      ["Reranker", "Model that re-scores retrieved passages for relevance"],
      ["Saga", "Sequence of local transactions with compensating actions for multi-service workflows"]]
story += [H1("15. Glossary"), T(["Term", "Definition"], gl, [0.27, 0.73], bold_first=True),
          H1("16. Open Questions and Decisions"),
          T(["ID", "Item", "Status", "Resolved in"],
            [["OQ-01", "Event broker: Apache Kafka chosen", "Decided (v1.1)", "AGN-DOC-05, AGN-DOC-11"],
             ["OQ-02", "Default LLM: Qwen3-1.7B chosen", "Decided (v1.1)", "AGN-DOC-13"],
             ["OQ-03", "Disease scope: tomato, potato, maize, rice, wheat; 22 classes", "Decided (v1.1)", "AGN-DOC-02, AGN-DOC-16"],
             ["OQ-04", "Market scope: tomato, onion, potato, paddy, maize, wheat; markets chosen by data-quality rule", "Decided (v1.1)", "AGN-DOC-02, AGN-DOC-17"],
             ["D-01", "No cloud deployment; releases are versioned artefacts", "Decided", "This document"],
             ["D-02", "In-app messaging replaces WhatsApp", "Decided", "This document"],
             ["D-03", "Microservices with database per service", "Decided", "This document"],
             ["D-04", "All AI models are local, downloaded from Hugging Face", "Decided", "This document"]],
            [0.09, 0.47, 0.16, 0.28])]

build(doc, story)
print("ok")
