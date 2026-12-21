import sys, math
from agn_style import *
from registry import SERVICES, EVENTS, ADR, BR
import datamodel as dm
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.platypus import Flowable

OUT = sys.argv[1]
doc = AGNDoc(OUT, "AGN-DOC-05", "Microservices Architecture", "1.3", "20 December 2026", "Baseline")


def sname(i): return SERVICES[i][0]


# ---------------------------------------------------------------- drawing helpers
def box(d, x, y, w, h, t1, t2=None, fill=GREEN_L, stroke=GREEN, fs=7, bold=True):
    d.add(Rect(x, y, w, h, rx=3, ry=3, fillColor=fill, strokeColor=stroke, strokeWidth=0.8))
    d.add(String(x + w/2, y + h/2 + (2.5 if t2 else -2.5), t1, fontName="Sans-Bold" if bold else "Sans", fontSize=fs, fillColor=INK, textAnchor="middle"))
    if t2:
        d.add(String(x + w/2, y + h/2 - 7, t2, fontName="Sans", fontSize=5.8, fillColor=GREY, textAnchor="middle"))


def arrow(d, x1, y1, x2, y2, dashed=False, col=GREY, label=None):
    ln = Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=0.8)
    if dashed: ln.strokeDashArray = [3, 2]
    d.add(ln)
    a = math.atan2(y2 - y1, x2 - x1); L = 4.5
    d.add(Polygon([x2, y2, x2 - L*math.cos(a - .4), y2 - L*math.sin(a - .4), x2 - L*math.cos(a + .4), y2 - L*math.sin(a + .4)], fillColor=col, strokeColor=col))
    if label:
        d.add(String((x1 + x2)/2 + 3, (y1 + y2)/2, label, fontName="Sans", fontSize=5.8, fillColor=GREY))


def band(d, y, h, label):
    d.add(Rect(0, y, 480, h, fillColor=colors.HexColor("#FAFBFA"), strokeColor=RULE, strokeWidth=0.5))
    d.add(String(4, y + h - 9, label, fontName="Sans-Bold", fontSize=6.3, fillColor=EARTH))


def container_diagram():
    d = Drawing(480, 590)
    # client
    band(d, 545, 42, "CLIENT")
    box(d, 150, 551, 180, 28, "Web client", "React · TypeScript · PWA · 5 languages", fill=colors.white, stroke=EARTH)
    # edge
    band(d, 495, 44, "EDGE")
    box(d, 110, 501, 260, 30, "SVC-01 api-gateway (Kong, DB-less)", "TLS · JWT check (JWKS) · rate limits · request ID · REST + WebSocket")
    arrow(d, 240, 551, 240, 531, label="HTTPS / WSS")
    # business
    band(d, 330, 158, "BUSINESS SERVICES  (REST via gateway · gRPC internal · own database)")
    row1 = ["SVC-02", "SVC-03", "SVC-11", "SVC-12", "SVC-13", "SVC-14", "SVC-15"]
    w = 62; gap = (480 - 14 - 7*w)/6
    for i, s in enumerate(row1):
        x = 7 + i*(w + gap)
        box(d, x, 425, w, 36, s, sname(s).replace("-service", ""), fs=6.6)
    row2 = ["SVC-04", "SVC-08", "SVC-09", "SVC-10"]
    w2 = 100; gap2 = (480 - 40 - 4*w2)/3
    for i, s in enumerate(row2):
        x = 20 + i*(w2 + gap2)
        box(d, x, 350, w2, 36, s, sname(s).replace("-service", ""), fs=6.8)
    arrow(d, 240, 501, 240, 465)
    # ai serving
    band(d, 245, 78, "MODEL-SERVING SERVICES  (gRPC only · no public routes · models from local store)")
    row3 = [("SVC-05", "knowledge", "embeddings · reranker · hybrid search"), ("SVC-06", "llm-inference", "Qwen3-1.7B · llama.cpp on host"),
            ("SVC-07", "speech-language", "IndicConformer · Whisper · IndicTrans2 · TTS")]
    for i, (s, n, sub) in enumerate(row3):
        x = 30 + i*150
        box(d, x, 258, 120, 40, f"{s} {n}", sub, fill=colors.HexColor("#F1EEE6"), stroke=EARTH, fs=6.8)
    arrow(d, 60, 350, 80, 298, label="gRPC")
    arrow(d, 100, 350, 230, 298)
    arrow(d, 115, 350, 375, 298)
    arrow(d, 200, 350, 110, 298)
    d.add(String(472, 336, "SVC-08 and SVC-10 host their own models (MDL-07, 08, 09) · all sync calls: Section 6.1", fontName="Sans-It", fontSize=5.8, fillColor=GREY, textAnchor="end"))
    # kafka
    band(d, 195, 44, "EVENT BACKBONE")
    box(d, 20, 201, 440, 26, "Apache Kafka (KRaft) — one topic per event type · CloudEvents JSON · outbox publishers · idempotent consumers", fill=colors.white, stroke=GREEN, fs=6.6, bold=True)
    arrow(d, 165, 350, 165, 227, dashed=True, label="events")
    arrow(d, 315, 350, 315, 227, dashed=True)
    arrow(d, 465, 425, 465, 227, dashed=True)
    # data
    band(d, 95, 94, "DATA AND MODEL STORES  (each owned by one service; no cross-service table access)")
    stores = [("PostgreSQL 16", "1 DB + role per service", "PostGIS · pgvector"), ("Redis", "cache · rate limits", "presence · locks"),
              ("MinIO", "bucket per owner", "images · audio · docs"), ("MLflow", "experiments", "model registry"),
              ("Model store", "local volume", "pinned HF revisions")]
    for i, (a, b, c) in enumerate(stores):
        x = 12 + i*94
        d.add(Rect(x, 112, 84, 50, rx=8, ry=8, fillColor=colors.white, strokeColor=GREY, strokeWidth=0.8))
        d.add(String(x + 42, 147, a, fontName="Sans-Bold", fontSize=6.8, fillColor=INK, textAnchor="middle"))
        d.add(String(x + 42, 136, b, fontName="Sans", fontSize=5.8, fillColor=GREY, textAnchor="middle"))
        d.add(String(x + 42, 127, c, fontName="Sans", fontSize=5.8, fillColor=GREY, textAnchor="middle"))
    d.add(String(240, 99, "AGMARKNET API and historical archive are read only by market-data-service", fontName="Sans-It", fontSize=5.8, fillColor=GREY, textAnchor="middle"))
    # observability
    band(d, 10, 78, "OBSERVABILITY")
    obs = [("OpenTelemetry Collector", "traces · metrics · logs"), ("Prometheus", "metrics + alert rules"), ("Grafana", "dashboards"), ("Tempo / Loki", "traces · logs (candidate)")]
    for i, (a, b) in enumerate(obs):
        box(d, 20 + i*115, 28, 100, 32, a, b, fill=colors.white, stroke=GREY, fs=6.4)
    return d


class Fig(Flowable):
    def __init__(self, d, caption):
        super().__init__(); self.d = d; self.caption = caption
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.d.height + 20
    def draw(self):
        from reportlab.graphics import renderPDF
        renderPDF.draw(self.d, self.canv, (self.aw - self.d.width)/2, 16)
        self.canv.setFont("Sans-It", 8); self.canv.setFillColor(GREY)
        self.canv.drawCentredString(self.aw/2, 2, self.caption)


def layer_diagram():
    d = Drawing(480, 210)
    layers = [("api/", "FastAPI routers, request/response models, auth dependencies (REST)"),
              ("grpc/", "gRPC servicers generated from contracts/proto"),
              ("service/", "Use-case logic; enforces business rules (BR-…); transaction boundaries"),
              ("domain/", "Entities, value objects, domain errors (<MOD>_<REASON>)"),
              ("repository/", "SQLAlchemy 2 async data access; only layer that touches the database"),
              ("events/", "Outbox writer, Kafka publisher relay, idempotent consumers"),
              ("clients/", "gRPC clients to other services with timeout, retry and circuit breaker")]
    y = 180
    for i, (a, b) in enumerate(layers):
        box(d, 20, y, 110, 22, a, None, fill=GREEN_L, fs=7)
        d.add(String(140, y + 8, b, fontName="Sans", fontSize=7, fillColor=INK))
        y -= 28
    d.add(Rect(10, 0, 460, 208, fillColor=None, strokeColor=RULE, strokeWidth=0.6))
    return d


# ---------------------------------------------------------------- service cards
CARDS = {
 "SVC-01": dict(resp="Single entry point for the web client. Terminates TLS, validates JWT signatures against identity-service's JWKS, enforces BR-PLT-001 and module rate limits (Redis-backed), assigns X-Request-ID, routes REST and upgrades WebSocket connections to messaging-service.",
               data="None (declarative kong.yml in the repository)", rest="Routes /api/v1/* to owning services; /ws to messaging-service", grpc="—", pub="—", con="—",
               deps="All business services (HTTP upstreams); identity-service (JWKS)", proc="kong", scale="Stateless; 1 replica locally", fb="Unhealthy upstream returns 503 with PLT_SERVICE_UNAVAILABLE"),
 "SVC-02": dict(resp="Accounts, credentials, sessions, roles, Expert and Dealer verification, suspensions; issues JWTs and publishes JWKS; stores the platform audit log.",
               data="agn_identity: users, credentials, refresh_tokens, verification_applications, role_assignments, audit_log", rest="/api/v1/auth/*, /api/v1/users/*, /api/v1/verifications/*, /api/v1/admin/audit",
               grpc="GetUserSummary", pub="identity.user.registered, role.changed, verification.decided, user.suspended, user.deleted", con="platform.audit.recorded, community.content.moderated (sanctions)",
               deps="media-service (verification documents)", proc="api, worker", scale="Stateless API; worker single consumer group", fb="If down, existing access tokens keep working until expiry (gateway validates locally)"),
 "SVC-03": dict(resp="Farmer, expert and dealer profile data: language, district, location, crops, expertise; the crop catalogue and district reference data.",
               data="agn_profile: profiles, profile_crops, expert_expertise, crops, districts", rest="/api/v1/profiles/*, /api/v1/catalogue/*",
               grpc="GetProfile, ListExperts", pub="profile.profile.updated", con="identity.user.registered, role.changed, verification.decided, user.deleted",
               deps="—", proc="api, worker", scale="Stateless; profiles cached in Redis", fb="Callers use cached profile or user's JWT language claim"),
 "SVC-04": dict(resp="Assistant sessions and the LangGraph workflow: language handling, query rewriting, retrieval, safety checks, generation, citation verification, tool calls, fallbacks.",
               data="agn_assistant: sessions, turns, citations, ratings, tool_calls", rest="/api/v1/assistant/sessions/*, /api/v1/assistant/ask (SSE stream)",
               grpc="—", pub="—", con="profile.profile.updated, knowledge.document.indexed / retired (cache invalidation), identity.user.deleted",
               deps="knowledge (Search), llm-inference (Generate), speech-language (Transcribe, Translate, Synthesize), market-data (GetLatestPrice), disease (ListDiagnoses), profile (GetProfile)",
               proc="api", scale="Stateless; concurrency bounded by llm-inference", fb="LLM down: sources only (NFR-PLT-REL-004); speech down: text only"),
 "SVC-05": dict(resp="Verified corpus: document intake, chunking, multilingual embeddings, BM25 index, pgvector index, reranking; serves hybrid search.",
               data="agn_knowledge: documents, chunks (tsvector + vector), index_versions; MinIO bucket knowledge-docs", rest="/api/v1/admin/knowledge/* (admin only)",
               grpc="Search, GetDocument", pub="knowledge.document.added, document.indexed, document.retired", con="knowledge.document.added (own indexing worker)",
               deps="media-service (uploads)", proc="api, grpc, worker", scale="Search replicas share pgvector; one indexing worker", fb="Reranker unavailable: return hybrid-score order, flagged"),
 "SVC-06": dict(resp="gRPC facade (Generate, ModelInfo) over llama.cpp llama-server running natively on the macOS host with Metal (ADR-016); streaming, slot and queue limits, warm-up and version reporting for MDL-01.",
               data="None (model files from the local model store)", rest="Health and metrics only", grpc="Generate (server-streaming), ModelInfo",
               pub="—", con="—", deps="llama-server on host.docker.internal (MDL-01 from the local model store)", proc="grpc", scale="One replica; 2 llama.cpp slots, queue depth 8", fb="Queue full: RESOURCE_EXHAUSTED; host server missing: not ready; caller degrades"),
 "SVC-07": dict(resp="Speech-to-text (IndicConformer for hi, kn, te, ta; Whisper for en and language identification), translation with agricultural glossary (IndicTrans2), text-to-speech on demand (Indic Parler-TTS) — MDL-04, 04E, 05, 06.",
               data="None persistent; Redis cache of translations and synthesised audio keys; MinIO bucket tts-cache", rest="Health and metrics only",
               grpc="Transcribe, DetectLanguage, Translate, Synthesize", pub="—", con="—", deps="Model store, media-service", proc="grpc", scale="One replica per model family locally",
               fb="Each RPC fails fast with UNAVAILABLE; callers fall back to text"),
 "SVC-08": dict(resp="Leaf image quality checks, leaf gate, disease classification and calibration, guidance retrieval, diagnosis history, expert labels, model version management.",
               data="agn_disease: diagnoses, predictions, labels, model_versions", rest="/api/v1/diagnoses/*, /api/v1/admin/disease-models/*",
               grpc="ListDiagnoses, GetDiagnosis", pub="disease.diagnosis.requested, diagnosis.completed, model.promoted", con="disease.diagnosis.requested (async path), model.promoted (reload), identity.user.deleted",
               deps="media-service (images), knowledge (Search guidance), MLflow (model registry)", proc="api, worker", scale="Inference worker pool; API stateless", fb="Model unavailable: request queued, user notified later"),
 "SVC-09": dict(resp="AGMARKNET ingestion and backfill, validation, quarantine, de-duplication, price and arrival history, latest prices, market comparison, price alerts, forecast read model.",
               data="agn_market_data: markets, commodities, price_observations (partitioned), quarantine, ingestion_runs, alerts, forecasts_read", rest="/api/v1/markets/*, /api/v1/prices/*, /api/v1/alerts/*, /api/v1/forecasts/*, /api/v1/admin/ingestion/*",
               grpc="GetLatestPrice, GetSeries (streaming)", pub="market.price.ingested, ingestion.completed, alert.triggered", con="market.price.ingested (alert evaluator), forecast.forecast.published (read model)",
               deps="AGMARKNET API, archive files", proc="api, worker, scheduler", scale="API stateless; one scheduler (leader lock)", fb="Source down: retry with backoff, run marked Failed, resume next run"),
 "SVC-10": dict(resp="Series building, intermittency classification, backtesting, model selection, fitting and forecast generation (statistical, ML, Chronos-Bolt), MLflow tracking, drift checks, dealer-demand forecasts.",
               data="agn_forecasting: series_registry, backtests, model_selections, forecasts, demand_signals; MLflow artefacts", rest="/api/v1/admin/forecasting/* (runs, reports)",
               grpc="—", pub="forecast.forecast.published", con="market.price.ingested (drift), market.ingestion.completed, dealer.inquiry.recorded",
               deps="market-data (GetSeries), MLflow, model store (Chronos-Bolt)", proc="api, worker, scheduler", scale="Training worker pool; one scheduler", fb="Run fails: last published forecast stays, marked with its date"),
 "SVC-11": dict(resp="Posts, comments, votes, tags, feeds, multilingual full-text search, expert verification, reports, holds and moderation, sanctions.",
               data="agn_community: posts, comments, votes, reports, moderation_actions, post_translations, blocked_terms", rest="/api/v1/posts/*, /api/v1/comments/*, /api/v1/reports/*, /api/v1/moderation/*",
               grpc="—", pub="community.post.created, comment.created, answer.verified, content.moderated", con="identity.role.changed, user.suspended, user.deleted",
               deps="speech-language (Translate), media-service", proc="api, worker", scale="Stateless; hot feeds cached", fb="Translation down: original text shown"),
 "SVC-12": dict(resp="Dealer shops, categories, geolocation, PostGIS radius search and ranking, reviews, verification status and expiry, dealer inquiries.",
               data="agn_dealer: dealers, dealer_categories, reviews, review_replies, inquiries, district_centroids", rest="/api/v1/dealers/*, /api/v1/reviews/*",
               grpc="—", pub="dealer.inquiry.recorded, review.created", con="identity.role.changed, verification.decided, user.deleted",
               deps="messaging (HasDealerReplied)", proc="api, worker", scale="Stateless; GiST index", fb="Messaging down: review eligibility check fails closed with retry message"),
 "SVC-13": dict(resp="Conversations, participants, messages, receipts, edits, blocks, groups, expert suggestions; hosts the WebSocket real-time hub for messages and notifications.",
               data="agn_messaging: conversations, participants, messages, receipts, blocks, user_directory (replica); Redis presence", rest="/api/v1/conversations/*, /api/v1/blocks/*; WebSocket /ws",
               grpc="HasDealerReplied", pub="messaging.message.sent, message.transcribed", con="identity.user.registered, role.changed, user.suspended, user.deleted, profile.profile.updated, notification.notification.created, messaging.message.sent (voice transcription)",
               deps="speech-language (Transcribe, Translate), profile (ListExperts), media-service", proc="api (HTTP + WebSocket), worker", scale="WebSocket fan-out across replicas via Redis pub/sub", fb="WebSocket down: client falls back to HTTP polling"),
 "SVC-14": dict(resp="Creates, stores and de-duplicates in-app notifications from domain events, applies preferences, maintains unread counts.",
               data="agn_notification: notifications, preferences, processed_events", rest="/api/v1/notifications/*, /api/v1/notification-preferences",
               grpc="—", pub="notification.notification.created", con="market.alert.triggered, community.comment.created, answer.verified, content.moderated, identity.verification.decided, disease.diagnosis.completed, dealer.review.created, messaging.message.sent, profile.profile.updated, identity.user.deleted",
               deps="—", proc="api, worker", scale="Consumer group per partition", fb="Down: events wait in Kafka; nothing lost"),
 "SVC-15": dict(resp="Upload sessions, file validation, image re-encoding and EXIF stripping, MinIO storage, presigned URLs, ownership checks, deletion.",
               data="agn_media: media_objects, upload_sessions; MinIO buckets per owner service", rest="/api/v1/media/uploads/*",
               grpc="GetObject, GetSignedUrl, DeleteObject", pub="—", con="identity.user.deleted", deps="MinIO", proc="api, grpc", scale="Stateless", fb="Uploads refused with retry message; existing objects unaffected"),
}


def card(sid):
    c = CARDS[sid]; name, db, rp, gp = SERVICES[sid]
    total = A4[0] - 40*mm
    L = ParagraphStyle("l5", parent=S["cellb"], textColor=GREEN)
    rows = [[Paragraph(f"{sid} — {name}", ParagraphStyle("ch", parent=S["th"], fontSize=9)), ""],
            [Paragraph("Responsibility", L), Paragraph(c["resp"], S["cell"])],
            [Paragraph("Owns data", L), Paragraph(dm.owned_data_text(sid), S["cell"])],
            [Paragraph("REST (via gateway)", L), Paragraph(c["rest"], S["cell"])],
            [Paragraph("gRPC served", L), Paragraph(c["grpc"], S["cell"])],
            [Paragraph("Publishes", L), Paragraph(", ".join(e for e, v in EVENTS.items() if v[0] == sid) or ("platform.audit.recorded.v1 (audited actions)" if sid != "SVC-01" else "—"), S["cell"])],
            [Paragraph("Consumes", L), Paragraph(", ".join(e for e, v in EVENTS.items() if sid in v[2]) or "—", S["cell"])],
            [Paragraph("Calls (sync)", L), Paragraph(c["deps"], S["cell"])],
            [Paragraph("Processes · ports", L), Paragraph(f"{c['proc']} · HTTP {rp}" + (f" · gRPC {gp}" if gp else ""), S["cell"])],
            [Paragraph("Scaling", L), Paragraph(c["scale"], S["cell"])],
            [Paragraph("Degradation", L), Paragraph(c["fb"], S["cell"])]]
    t = Table(rows, colWidths=[0.2*total, 0.8*total])
    t.setStyle(TableStyle([("SPAN", (0, 0), (1, 0)), ("BACKGROUND", (0, 0), (-1, 0), GREEN), ("BACKGROUND", (0, 1), (0, -1), GREEN_L),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (-1, -1), 0.6, RULE), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                           ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
                           ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
    return [KeepTogether([t]), SP(9)]


# ---------------------------------------------------------------- sync call matrix
SYNC = [
    ("SVC-04", "SVC-05", "Search", "1.5 s", "2 (idempotent)", "No retrieval → BR-AST-001 fallback"),
    ("SVC-04", "SVC-06", "Generate (stream)", "5 s first token; 30 s total", "0", "Return cited sources only"),
    ("SVC-04", "SVC-07", "Transcribe / Translate / Synthesize", "10 s / 3 s / 8 s", "1", "Text-only interaction"),
    ("SVC-04", "SVC-09", "GetLatestPrice", "800 ms", "2", "\u201cPrice data temporarily unavailable\u201d"),
    ("SVC-04", "SVC-08", "ListDiagnoses", "800 ms", "2", "Tool result unavailable"),
    ("SVC-04", "SVC-03", "GetProfile", "300 ms", "2", "Use cached profile / JWT claims"),
    ("SVC-08", "SVC-05", "Search (guidance by crop + disease)", "1.5 s", "2", "Show diagnosis without guidance, retry link"),
    ("SVC-08", "SVC-15", "GetObject", "2 s", "2", "Diagnosis fails with retry message"),
    ("SVC-10", "SVC-09", "GetSeries (stream)", "60 s", "3 with backoff", "Training run skipped for that series"),
    ("SVC-11", "SVC-07", "Translate", "3 s", "1", "Original text shown"),
    ("SVC-13", "SVC-07", "Transcribe / Translate", "10 s / 3 s", "3 (worker, backoff)", "Voice note without transcript"),
    ("SVC-13", "SVC-03", "ListExperts", "500 ms", "2", "Suggestions omitted; user searches manually"),
    ("SVC-12", "SVC-13", "HasDealerReplied", "500 ms", "2", "Review refused with retry message (fail closed)"),
    ("SVC-02", "SVC-15", "GetSignedUrl", "1 s", "2", "Documents temporarily unavailable to reviewer"),
    ("SVC-05", "SVC-15", "GetObject", "5 s", "3 (worker)", "Indexing retried"),
]

import doc04_rules, re as _re
_enf = {}
for r in doc04_rules.R:
    for sv in _re.findall(r"SVC-\d{2}", r[5]):
        _enf.setdefault(sv, []).append(r[0])
ENF = [[f"{k} {SERVICES[k][0]}", ", ".join(_enf[k])] for k in SERVICES if k in _enf]
ENF.append(["All services", ", ".join(r[0] for r in doc04_rules.R if "All services" in r[5]) + " (via user-deleted and audit events)"])

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", "Baseline: container view, 15 confirmed services, communication model, event catalogue, runtime topology, ADR-001 to ADR-015"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Owned-data lists, PostgreSQL extensions, MinIO buckets and replica tables now generated from the shared data model used by AGN-DOC-08 and 09; receipts stored as participant watermarks; replicas named user_directory"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Model runtimes from AGN-DOC-13: llm-inference-service is a gRPC facade over llama.cpp on the macOS host (ADR-016); speech models IndicConformer, Whisper, IndicTrans2, Indic Parler-TTS; OQ-ARC-02 resolved"],
             ["1.3", "20 Dec 2026", "AgroNova Engineering", "ADR-015 refined from AGN-DOC-18 tests: full-field events with a version per producer, and tombstones for deleted users"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document fixes the structure of AgroNova: which services exist, what each owns, how they communicate "
            "and why. Detailed contracts are in AGN-DOC-06, data models in AGN-DOC-08 and 09, Kafka topic configuration in "
            "AGN-DOC-11, and runtime interactions in AGN-DOC-07."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-01 Project Blueprint (v1.2)", "Principles AP-01 to AP-12; preliminary service map confirmed here"],
             ["AGN-DOC-02 PRD (v1.1)", "Quality attributes driving the design"],
             ["AGN-DOC-04 Business Rules Catalogue", "Each rule's enforcing service matches the ownership here"],
             ["AGN-DOC-06, 07, 11, 18, 19", "Elaborate contracts, sequences, events, consistency and resilience"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Architectural Drivers"),
          T(["Driver", "Source", "Architectural response"],
            [["Independent features evolving at different speeds", "O-06, user direction", "Microservices with database per service (ADR-001)"],
             ["Local AI models with large memory footprints", "C-02, AP-04, R-01", "Model serving isolated in dedicated services (ADR-008)"],
             ["Slow and bulk work: inference, ingestion, training, indexing", "AP-03", "Kafka events and per-service workers (ADR-002, ADR-012)"],
             ["No lost or duplicated effects", "NFR-PLT-REL-001, 005; NFR-MKT-REL-001", "Transactional outbox, idempotent consumers (ADR-005)"],
             ["Real-time messaging with receipts", "FR-MSG-004, 005; NFR-MSG-PERF-001", "WebSocket hub in messaging-service (ADR-009)"],
             ["Graceful degradation", "NFR-PLT-REL-003, 004", "Timeouts, retries, circuit breakers and fallbacks on every sync call (Section 6)"],
             ["Single developer machine, no cloud", "C-01", "One PostgreSQL server with per-service databases (ADR-007); Compose profiles"],
             ["Contracts that evolve safely", "NFR-PLT-MNT-003", "OpenAPI, protobuf and JSON Schema in contracts/, checked in CI (ADR-006)"],
             ["End-to-end visibility", "NFR-PLT-OBS-001 to 005", "OpenTelemetry everywhere; correlation ID in HTTP, gRPC and Kafka headers"]],
            [0.32, 0.25, 0.43]),
          PageBreak()]

story += [H1("3. Container View"),
          P("The C4 container view. Business services are reachable through the gateway; model-serving services are "
            "internal and speak gRPC only. Every service owns its data store; services share no tables."),
          Fig(container_diagram(), "Figure 3.1 — C4 container view of AgroNova"),
          PageBreak()]

story += [H1("4. Service Catalogue"),
          P("The fifteen services of AGN-DOC-01 Section 7 are confirmed without merges or splits (ADR-012). Each "
            "service may run several process types from one code base and image: <b>api</b> (HTTP), <b>grpc</b>, "
            "<b>worker</b> (Kafka consumers and background jobs) and <b>scheduler</b>."),
          T(["ID", "Service", "Database", "HTTP", "gRPC", "Type"],
            [[k, v[0], v[1] or "—", str(v[2]), str(v[3]) if v[3] else "—",
              "Edge" if k == "SVC-01" else ("Model serving" if k in ("SVC-05", "SVC-06", "SVC-07") else "Business")] for k, v in SERVICES.items()],
            [0.1, 0.27, 0.2, 0.1, 0.1, 0.23]),
          H2("4.1 Service details")]
for sid in SERVICES:
    story += card(sid)
story += [PageBreak()]

story += [H1("5. Internal Service Structure"),
          P("Every Python service is generated from the same template (NFR-PLT-MNT-002). Dependencies point downward "
            "only; the service layer depends on repository and client interfaces, injected through FastAPI dependencies, "
            "so tests replace them with fakes."),
          Fig(layer_diagram(), "Figure 5.1 — Layers inside every service"),
          H2("5.1 Shared library: agronova-common"),
          T(["Module", "Provides"],
            [["config", "pydantic-settings loader; reads BR parameters by key (e.g. dlr.radius.default) from versioned config"],
             ["logging", "Structured JSON logs with service, version, level, correlation ID"],
             ["telemetry", "OpenTelemetry setup for FastAPI, gRPC, SQLAlchemy, aiokafka, httpx"],
             ["auth", "JWT verification, role checks, service-to-service credentials"],
             ["events", "CloudEvents envelope, JSON Schema validation, outbox table model and relay, idempotent consumer base class"],
             ["resilience", "Timeout, retry with exponential backoff and jitter, circuit breaker decorators for gRPC clients"],
             ["errors", "Standard error body and <MOD>_<REASON> codes from AGN-DOC-04"],
             ["health", "/health/live and /health/ready endpoints with dependency checks"]],
            [0.2, 0.8], bold_first=True),
          H2("5.2 Repository layout"),
          T(["Path", "Content"],
            [["services/&lt;service&gt;/", "One folder per service: app/, tests/, migrations/ (Alembic), Dockerfile, pyproject.toml"],
             ["libs/agronova-common/", "Shared library (versioned, semantic versioning)"],
             ["contracts/openapi/, contracts/proto/, contracts/events/", "API specs, protobuf definitions, event JSON Schemas"],
             ["frontend/", "React web client"],
             ["ml/", "Training, evaluation and model-card generation for MDL-07, 08, 09 and baselines"],
             ["infrastructure/", "docker-compose files and profiles, Kong config, Kafka topics, observability config"],
             ["docs/", "This documentation set, ADRs, benchmarks"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("6. Communication Model"),
          T(["Interaction", "Mechanism", "Rule"],
            [["Client → platform", "REST (JSON) over HTTPS via gateway; SSE for assistant streaming; WebSocket for messaging and notifications", "Only route into the platform"],
             ["Service → service, needs an answer now", "gRPC (protobuf) with deadline", "Timeout, bounded retries for idempotent calls, circuit breaker, defined fallback"],
             ["Service → services, something happened", "Kafka event via transactional outbox", "Producer never calls consumers; consumers idempotent"],
             ["Long-running work inside a service", "Kafka event consumed by the service's own worker", "Request accepted immediately; result via event and notification"],
             ["Data another service needs often", "Event-carried state transfer into a local read replica (ADR-015)", "Replica is read-only and rebuilt from events"]],
            [0.27, 0.4, 0.33]),
          H2("6.1 Synchronous call matrix"),
          P("Every internal synchronous dependency, with its deadline, retry budget and fallback. Calls not listed here are not allowed."),
          T(["Caller", "Callee", "RPC", "Deadline", "Retries", "Fallback"],
            [[f"{a} {sname(a).replace('-service','')}", f"{b} {sname(b).replace('-service','')}", r, t, n, f] for a, b, r, t, n, f in SYNC],
            [0.15, 0.17, 0.2, 0.14, 0.1, 0.24]),
          P("Circuit breakers open after 5 consecutive failures or 50% failures over 20 calls, stay open 30 s, then "
            "half-open with one trial call. Exact values and per-service tuning are in AGN-DOC-19.", "small"),
          H2("6.2 Event catalogue"),
          P("One Kafka topic per event type, named exactly as the event. Partition keys keep related events ordered. "
            "Payload schemas, retention and partition counts are specified in AGN-DOC-06 and AGN-DOC-11."),
          T(["Event", "Producer", "Key", "Consumers"],
            [[e, p if p == "all" else f"{p} {sname(p).replace('-service','')}", k, ", ".join(c)] for e, (p, k, c) in EVENTS.items()],
            [0.38, 0.2, 0.14, 0.28]),
          PageBreak()]

story += [H1("7. Data Ownership"),
          T(["Store", "Arrangement", "Ownership rule"],
            [["PostgreSQL 16", "One server; one database and one login role per service (agn_&lt;service&gt;); extensions per database — PostGIS: " + ", ".join(SERVICES[x][1] for x in dm.DB_SERVICES if any("geography" in c[1] for n in dm.tables_of(x) if n in dm.T for c in dm.T[n]["cols"])) + "; pgvector: " + ", ".join(SERVICES[x][1] for x in dm.DB_SERVICES if any("vector(" in c[1] for n in dm.tables_of(x) if n in dm.T for c in dm.T[n]["cols"])), "A role can connect only to its own database (ADR-007)"],
             ["Redis", "One instance; key prefix agn:&lt;service&gt;: per AGN-DOC-01 naming; logical DB 0 for cache, 1 for rate limits and locks", "A service reads and writes only its own prefix; the gateway owns rate-limit keys"],
             ["MinIO", "One bucket per purpose group: " + ", ".join(sorted(set(dm.BUCKETS.values()))), "Only media-service holds write credentials; others use presigned URLs"],
             ["Kafka", "Topic per event; producer owns the schema", "Only the producing service publishes to its topics"],
             ["MLflow", "Experiments per model family; registry for MDL-07, 08, 09", "disease-service and forecasting-service own their registered models"],
             ["Local model store", "Read-only volume: /models/&lt;model-id&gt;/&lt;revision&gt;/ with checksum file", "Written only by the model download job (AGN-DOC-13)"]],
            [0.17, 0.5, 0.33]),
          H2("7.1 Read replicas by event-carried state transfer"),
          T(["Replica", "Held by", "Built from", "Used for"],
            [["user_directory", "messaging-service", "identity.*, profile.profile.updated", "BR-MSG-001, 006, 008 checks without a sync call"],
             ["user_directory", "community-service, dealer-service", "identity.role.changed, user.suspended, user.deleted", "BR-COM-004, BR-COM-006, BR-DLR-004"],
             ["user_directory", "notification-service", "profile.profile.updated, identity.user.deleted", "Notification text in the user's language"],
             ["district_centroids", "dealer-service", "Reference seed of profile-service districts", "Search origin when location is not shared"],
             ["forecasts_read", "market-data-service", "forecast.forecast.published", "Serving forecasts beside prices"]],
            [0.3, 0.2, 0.25, 0.25]),
          PageBreak()]

story += [H1("8. Runtime Topology (Local)"),
          P("AgroNova is not deployed; it runs on the developer machine with Docker Compose for development, "
            "testing and demonstration. Compose profiles let a developer start only what they need."),
          T(["Profile", "Starts", "Typical use"],
            [["infra", "PostgreSQL, Redis, Kafka (KRaft, single broker), MinIO, MLflow", "Always; base for every other profile"],
             ["core", "gateway, identity, profile, community, dealer, messaging, notification, media", "Non-AI feature work"],
             ["ai", "knowledge, llm-inference, speech-language, assistant, disease", "Assistant, voice and diagnosis work"],
             ["market", "market-data, forecasting", "Ingestion and forecasting work"],
             ["observability", "OpenTelemetry Collector, Prometheus, Grafana, trace and log backends", "Performance and failure testing"],
             ["frontend", "Vite dev server for the web client", "UI work"],
             ["full", "All of the above", "End-to-end tests, load tests, demonstrations"]],
            [0.15, 0.55, 0.3], bold_first=True),
          H2("8.1 Process inventory"),
          T(["Service", "Processes (containers)"],
            [[f"{k} {SERVICES[k][0]}", CARDS[k]["proc"]] for k in SERVICES], [0.45, 0.55]),
          NOTE("Memory budgets for model-serving containers, and the combined footprint of the full profile on the "
               "reference machine, are measured and fixed in AGN-DOC-13.", "Pending"),
          PageBreak()]

adrs = {
 "ADR-001": ("Accepted", "Features (assistant, diagnosis, market, community, dealers, messaging) change independently and have very different resource profiles.",
             "Split into services along module boundaries; each owns its database.", "Modular monolith (simpler, but contradicts the goal of independently versioned services and isolating model memory).",
             "More moving parts; needs contracts, outbox and tracing — all of which are explicit learning goals."),
 "ADR-002": ("Accepted", "Need durable, replayable events with per-key ordering for messages, prices and alerts.",
             "Apache Kafka in KRaft mode (no ZooKeeper); single broker locally, replication factor 1, topics created by script.", "RabbitMQ (simpler routing but no log replay); Redis Streams (lighter, weaker tooling).",
             "Replay enables backfills and consumer rebuilds; heavier than RabbitMQ on memory."),
 "ADR-003": ("Accepted", "Need JWT validation, rate limiting, request IDs and WebSocket proxying at the edge.",
             "Kong OSS in DB-less mode with declarative kong.yml in the repository; rate-limiting plugin with Redis policy.", "Nginx (would need custom Lua or auth service for JWT and limits); Traefik.",
             "Configuration is code and reviewed in pull requests."),
 "ADR-004": ("Accepted", "Internal calls need strict contracts, streaming (LLM tokens, series export) and deadlines.",
             "REST/JSON only at the edge; gRPC for every internal synchronous call.", "REST everywhere (no native streaming deadlines or generated stubs).",
             "Two contract styles to maintain; protobuf breaking-change checks added to CI."),
 "ADR-005": ("Accepted", "A service must never update its database and lose the matching event, or publish an event for a rolled-back change.",
             "Write events to an outbox table in the same transaction; a relay publishes to Kafka; consumers record processed event IDs.", "Dual writes; change data capture with Debezium (more infrastructure).",
             "At-least-once delivery with effectively-once processing."),
 "ADR-006": ("Accepted", "Producers and consumers evolve independently.",
             "CloudEvents 1.0 JSON envelope; payload JSON Schemas in contracts/events/, versioned in the event name (.v1); CI blocks incompatible changes.", "Avro with a schema registry (extra runtime component).",
             "No runtime registry; compatibility enforced at build time."),
 "ADR-007": ("Accepted", "Database per service is required, but one machine cannot comfortably run 12 PostgreSQL servers.",
             "One PostgreSQL 16 server; one database and one role per service; roles cannot connect to other databases.", "One server per service (memory cost); shared schema (violates AP-01).",
             "Logical isolation is preserved and enforced by grants; physical isolation is not."),
 "ADR-008": ("Accepted", "LLM, speech and embedding models need gigabytes of memory and slow warm-up.",
             "Dedicated model-serving services behind gRPC; business services never load these models.", "Load models inside each business service.",
             "Models upgrade and roll back without touching business code; one extra network hop."),
 "ADR-009": ("Accepted", "Messages and notifications both need real-time push over a single client connection.",
             "messaging-service hosts the WebSocket hub; it consumes notification.notification.created and pushes to connected clients; Redis pub/sub fans out across replicas.", "Separate real-time gateway service; notification-service owning its own socket.",
             "One connection per client; notification-service stays a pure event processor."),
 "ADR-010": ("Accepted", "Fifteen services share conventions, contracts and libraries.",
             "Single monorepo with libs/agronova-common and contracts/; CI builds only changed services.", "Repository per service.",
             "Atomic cross-service changes; CI path filtering required."),
 "ADR-011": ("Accepted", "Most work is I/O-bound (database, Kafka, gRPC).",
             "Python 3.12, FastAPI, SQLAlchemy 2 async, asyncpg, aiokafka, grpcio aio.", "Synchronous Flask stack.",
             "High concurrency per process; CPU-heavy inference stays in dedicated processes."),
 "ADR-012": ("Accepted", "Should any preliminary services be merged or split?",
             "Keep all fifteen. Long-running work runs as worker and scheduler processes of the owning service, not as new services.", "Merge notification into messaging; split ingestion and training into separate services.",
             "Ownership stays aligned with modules; process types scale independently."),
 "ADR-013": ("Accepted", "Ingestion and training run on schedules; only one instance may run each job.",
             "APScheduler in the service's scheduler process; a Redis lock with TTL ensures one active scheduler.", "Celery beat (extra broker usage and components); cron in containers.",
             "No extra infrastructure; jobs visible in service metrics."),
 "ADR-014": ("Accepted", "BR-PLT-002 requires one append-only audit log across services.",
             "Services publish platform.audit.recorded; identity-service stores it in audit_log and serves it to Administrators.", "Audit table in every service; separate audit service.",
             "Single query point; identity-service gains a consumer."),
 "ADR-015": ("Accepted", "messaging-service checks roles and blocks on every message; a sync call each time would add latency and coupling.",
             "Consume identity and profile events into a local user_directory read replica. Each event carries all the replicated fields its producer owns plus that producer's row version; the replica applies an event only if its version is newer, per producer; deleted users stay as tombstones (AGN-DOC-18).", "gRPC call to identity on every send.",
             "Permission checks stay local; replica is eventually consistent (seconds) and converges whatever the delivery order."),
}
story += [H1("9. Architecture Decision Records"),
          P("Short ADRs; full ADR files live in docs/adr/. Status values: Proposed, Accepted, Superseded.")]
for k, (st, ctx, dec, alt, cons) in adrs.items():
    story += [KeepTogether([T(["Field", f"{k} — {ADR[k]}"],
                             [["Status", st], ["Context", ctx], ["Decision", dec], ["Alternatives", alt], ["Consequences", cons]],
                             [0.18, 0.82], bold_first=True, zebra=False)]), SP(8)]
assert set(adrs) == {k for k in ADR if int(k[4:]) <= 15}

story += [PageBreak(), H1("10. Rule Enforcement Map"),
          P("Each business rule is enforced by the service that owns the data it constrains (from AGN-DOC-04)."),
          T(["Service", "Business rules enforced"], ENF,
            [0.32, 0.68], bold_first=True),
          H1("11. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-ARC-01", "Trace and log backends (Tempo and Loki, or Jaeger and plain file logs) within the memory budget", "AGN-DOC-19"],
             ["OQ-ARC-02", "LLM runtime: resolved as llama.cpp on the host (ADR-016)", "AGN-DOC-13"],
             ["OQ-ARC-03", "Partition counts and retention per topic", "AGN-DOC-11"]],
            [0.13, 0.62, 0.25])]

build(doc, story)
print("ok")
