import sys, math
from agn_style import *
from registry import STATES, EVENTS
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon, Circle, Group
from reportlab.platypus import Flowable

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused7.pdf"
doc = AGNDoc(OUT, "AGN-DOC-07", "Sequence and State Diagrams", "1.2", "20 December 2026", "Baseline")

BLUE = colors.HexColor("#2F5D8A")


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


def head(d, x2, y2, ang, col, open_=False):
    L = 5
    p = [x2, y2, x2 - L*math.cos(ang - .42), y2 - L*math.sin(ang - .42), x2 - L*math.cos(ang + .42), y2 - L*math.sin(ang + .42)]
    if open_:
        d.add(Line(p[0], p[1], p[2], p[3], strokeColor=col, strokeWidth=0.8))
        d.add(Line(p[0], p[1], p[4], p[5], strokeColor=col, strokeWidth=0.8))
    else:
        d.add(Polygon(p, fillColor=col, strokeColor=col))


# ---------------------------------------------------------------- sequence renderer
def seq(parts, steps, W=480):
    """parts: [(key, label)]; steps: ('m'|'r'|'e', a, b, text) | ('s', a, text) | ('n', a, b, text)."""
    n = len(parts); m = 34
    xs = {k: m + i*(W - 2*m)/(n - 1) for i, (k, _) in enumerate(parts)}
    rowh = 17
    H = 44 + rowh*len(steps) + 20
    d = Drawing(W, H)
    top = H - 6
    for k, lab in parts:
        x = xs[k]
        d.add(Rect(x - 31, top - 26, 62, 24, rx=3, ry=3, fillColor=GREEN_L, strokeColor=GREEN, strokeWidth=0.8))
        ls = lab.split("\n")
        for j, t in enumerate(ls):
            d.add(String(x, top - 12 - (j - (len(ls) - 1)/2)*7.5 - 2, t, fontName="Sans-Bold", fontSize=6.2, fillColor=INK, textAnchor="middle"))
        ll = Line(x, top - 26, x, 6, strokeColor=RULE, strokeWidth=0.8); ll.strokeDashArray = [2, 2]; d.add(ll)
    y = top - 26 - 14
    num = 0
    for st in steps:
        kind = st[0]
        if kind in "mre":
            _, a, b, txt = st; num += 1
            x1, x2 = xs[a], xs[b]
            col = {"m": INK, "r": GREY, "e": BLUE}[kind]
            ln = Line(x1, y, x2, y, strokeColor=col, strokeWidth=0.8)
            if kind in "re": ln.strokeDashArray = [3, 2]
            d.add(ln)
            head(d, x2, y, 0 if x2 > x1 else math.pi, col, open_=(kind != "m"))
            cx = (x1 + x2)/2
            d.add(String(cx, y + 2.5, f"{num}. {txt}", fontName="Sans", fontSize=5.9, fillColor=col, textAnchor="middle"))
        elif kind == "s":
            _, a, txt = st; num += 1
            x = xs[a]
            d.add(Line(x, y + 4, x + 12, y + 4, strokeColor=INK, strokeWidth=0.7))
            d.add(Line(x + 12, y + 4, x + 12, y - 3, strokeColor=INK, strokeWidth=0.7))
            d.add(Line(x + 12, y - 3, x + 2, y - 3, strokeColor=INK, strokeWidth=0.7))
            head(d, x + 1, y - 3, math.pi, INK)
            anchor_right = x > W - 150
            d.add(String(x + (-4 if anchor_right else 16), y - 1, f"{num}. {txt}", fontName="Sans", fontSize=5.9, fillColor=INK, textAnchor="end" if anchor_right else "start"))
        elif kind == "n":
            _, a, b, txt = st
            x1, x2 = min(xs[a], xs[b]) - 28, max(xs[a], xs[b]) + 28
            d.add(Rect(x1, y - 5, x2 - x1, 12, fillColor=colors.HexColor("#FFF7E6"), strokeColor=EARTH, strokeWidth=0.5))
            d.add(String((x1 + x2)/2, y - 1.5, txt, fontName="Sans-It", fontSize=5.9, fillColor=EARTH, textAnchor="middle"))
        y -= rowh
    return d


# ---------------------------------------------------------------- state renderer
def statemachine(states, trans, initial, finals=(), W=480, cols=4, rows=None):
    """states: {name: (col, row)}; trans: [(from, to, label)]."""
    rows = rows or (max(r for c, r in states.values()) + 1)
    cw = (W - 40)/cols; rh = 62
    H = rows*rh + 30
    d = Drawing(W, H)
    pos = {s: (30 + c*cw + cw/2 - 10, H - 30 - r*rh) for s, (c, r) in states.items()}
    bw, bh = 86, 22
    pairs = {(a, b) for a, b, _ in trans}

    def edge(p, q):
        (x1, y1), (x2, y2) = p, q
        dx, dy = x2 - x1, y2 - y1
        if abs(dx)*bh > abs(dy)*bw:
            t = (bw/2)/abs(dx) if dx else 0
        else:
            t = (bh/2)/abs(dy) if dy else 0
        return x1 + dx*t, y1 + dy*t

    badges = []
    for k, (a, b, lab) in enumerate(trans, 1):
        p, q = pos[a], pos[b]
        if a == b:
            x, yy = p
            d.add(Line(x + bw/2, yy + 4, x + bw/2 + 12, yy + 4, strokeColor=GREY, strokeWidth=0.7))
            d.add(Line(x + bw/2 + 12, yy + 4, x + bw/2 + 12, yy - 4, strokeColor=GREY, strokeWidth=0.7))
            d.add(Line(x + bw/2 + 12, yy - 4, x + bw/2, yy - 4, strokeColor=GREY, strokeWidth=0.7))
            head(d, x + bw/2, yy - 4, math.pi, GREY)
            badges.append((x + bw/2 + 12, yy, k))
            continue
        off = 4 if (b, a) in pairs else 0
        ang = math.atan2(q[1] - p[1], q[0] - p[0])
        ox, oy = -math.sin(ang)*off, math.cos(ang)*off
        s1 = edge(p, q); s2 = edge(q, p)
        x1, y1, x2, y2 = s1[0] + ox, s1[1] + oy, s2[0] + ox, s2[1] + oy
        d.add(Line(x1, y1, x2, y2, strokeColor=GREY, strokeWidth=0.7))
        head(d, x2, y2, ang, GREY)
        badges.append(((x1 + x2)/2 + ox*1.8, (y1 + y2)/2 + oy*1.8, k))
    for s, (x, yy) in pos.items():
        fin = s in finals
        d.add(Rect(x - bw/2, yy - bh/2, bw, bh, rx=8, ry=8, fillColor=colors.white if not fin else colors.HexColor("#F1EEE6"),
                   strokeColor=GREEN if not fin else EARTH, strokeWidth=1))
        d.add(String(x, yy - 2.5, s, fontName="Sans-Bold", fontSize=6.6, fillColor=INK, textAnchor="middle"))
    for bx, by, k in badges:
        d.add(Circle(bx, by, 5.2, fillColor=colors.white, strokeColor=BLUE, strokeWidth=0.7))
        d.add(String(bx, by - 2.2, str(k), fontName="Sans-Bold", fontSize=6, fillColor=BLUE, textAnchor="middle"))
    ix, iy = pos[initial]
    d.add(Circle(ix - bw/2 - 16, iy, 4, fillColor=INK, strokeColor=INK))
    d.add(Line(ix - bw/2 - 12, iy, ix - bw/2, iy, strokeColor=INK, strokeWidth=0.8))
    head(d, ix - bw/2, iy, 0, INK)
    return d


# ---------------------------------------------------------------- sequence content
SEQS = [
 ("SD-01", "Ask the assistant by voice (Kannada)", "UC-AST-02, UC-AST-01, UC-VOX-01, UC-VOX-03",
  "API-15-001, API-15-002, API-04-005, API-04-006; gRPC Transcribe, Translate, Search, Generate, Synthesize",
  [("C", "Web client"), ("G", "api-gateway"), ("MD", "media-service"), ("A", "assistant-\nservice"), ("SP", "speech-\nlanguage"), ("K", "knowledge-\nservice"), ("L", "llm-\ninference")],
  [("m", "C", "MD", "start upload (assistant_audio)"), ("r", "MD", "C", "upload_id + presigned URL"),
   ("n", "C", "MD", "client PUTs audio to MinIO, then completes upload"), ("r", "MD", "C", "media_id"),
   ("m", "C", "G", "POST /ask {media_id}"), ("m", "G", "A", "JWT ok · BR-PLT-001, BR-AST-006"),
   ("m", "A", "SP", "Transcribe(media_id, hint=kn)"), ("r", "SP", "A", "text, kn, conf 0.84"),
   ("r", "A", "C", "SSE meta (transcript)"), ("m", "A", "SP", "Translate kn→en"), ("r", "SP", "A", "query (en)"),
   ("s", "A", "rewrite with session + profile"), ("m", "A", "K", "Search(query, crops, district)"),
   ("r", "K", "A", "passages, rerank 0.61 ≥ 0.35"), ("s", "A", "safety check (BR-AST-003)"),
   ("m", "A", "L", "Generate(prompt, stream)"), ("r", "L", "A", "token stream (en)"),
   ("s", "A", "verify citations per sentence"), ("m", "A", "SP", "Translate sentence en→kn"), ("r", "SP", "A", "sentence (kn)"),
   ("r", "A", "C", "SSE token + citation (repeat)"), ("r", "A", "C", "SSE done {audio_url}"),
   ("m", "C", "A", "GET /turns/{id}/audio"), ("m", "A", "SP", "Synthesize(text, kn)"), ("r", "SP", "A", "media_id"), ("r", "A", "C", "audio")],
  ["Answers are generated in English and translated sentence by sentence; AGN-DOC-14 confirms or replaces this baseline after per-language evaluation.",
   "Each streamed chunk is a translated, citation-checked sentence, so nothing unsupported reaches the client (BR-AST-002).",
   "Low transcription confidence (< 0.70, BR-VOX-002) sets needs_confirmation in the meta event; the client asks the user before step 9."]),
 ("SD-02", "Assistant fallbacks", "UC-AST-01 (alternate and exception flows)", "API-04-005; NFR-PLT-REL-004",
  [("C", "Web client"), ("A", "assistant-\nservice"), ("K", "knowledge-\nservice"), ("L", "llm-\ninference"), ("M", "messaging-\nservice")],
  [("n", "C", "L", "[alt 1] retrieval below threshold"), ("m", "A", "K", "Search(query)"), ("r", "K", "A", "best rerank 0.21 < 0.35"),
   ("r", "A", "C", "SSE fallback {low_relevance}"), ("m", "C", "M", "Ask an expert → UC-MSG-01"),
   ("n", "C", "L", "[alt 2] LLM unavailable or breaker open"), ("m", "A", "K", "Search(query)"), ("r", "K", "A", "passages"),
   ("m", "A", "L", "Generate (deadline 5 s first token)"), ("r", "L", "A", "UNAVAILABLE / DEADLINE_EXCEEDED"),
   ("s", "A", "breaker records failure"), ("r", "A", "C", "SSE fallback {llm_unavailable, sources}"),
   ("n", "C", "L", "[alt 3] restricted pesticide request"), ("s", "A", "safety policy match (BR-AST-003)"),
   ("r", "A", "C", "SSE fallback {safety, citation}")],
  ["The fallback is a normal 200 stream, not an error; the client renders sources or the safety notice.",
   "Breaker thresholds and half-open behaviour are defined in AGN-DOC-19."]),
 ("SD-03", "Diagnose a leaf image (synchronous path)", "UC-DIS-01", "API-15-001/002, API-08-001; gRPC GetObject, Search",
  [("C", "Web client"), ("MD", "media-service"), ("D", "disease-\nservice"), ("K", "knowledge-\nservice"), ("DB", "agn_disease")],
  [("s", "C", "resize ≤ 1,600 px (BR-DIS-001)"), ("m", "C", "MD", "upload diagnosis_image"), ("s", "MD", "validate, re-encode, strip EXIF"),
   ("r", "MD", "C", "media_id"), ("m", "C", "D", "POST /diagnoses {media_id, crop_hint}"), ("m", "D", "MD", "GetObject(media_id)"),
   ("r", "MD", "D", "image bytes"), ("s", "D", "quality checks (BR-DIS-002)"), ("s", "D", "leaf gate ≥ 0.50 (BR-DIS-003)"),
   ("s", "D", "classify + temperature scaling"), ("s", "D", "top1 0.87, margin 0.62 → DIAGNOSED"),
   ("m", "D", "K", "Search(crop, disease_code, lang)"), ("r", "K", "D", "guidance passages"),
   ("m", "D", "DB", "insert diagnosis + predictions"), ("r", "D", "C", "201 {top3, guidance, citations, model_version}")],
  ["Quality or gate failure returns 422 DIS_POOR_QUALITY or DIS_NOT_A_LEAF after step 8 or 9; no prediction is stored.",
   "Top-1 < 0.60 or margin < 0.15 returns outcome UNSURE with an Ask-an-expert action (UC-DIS-03).",
   "The synchronous path does not publish disease.diagnosis.completed.v1, because the user already has the result."]),
 ("SD-04", "Diagnose a leaf image (queued path) and notify", "UC-DIS-01 (alternate flow), FR-DIS-010", "API-08-001; events disease.diagnosis.requested.v1, disease.diagnosis.completed.v1, notification.notification.created.v1",
  [("C", "Web client"), ("DA", "disease API"), ("KF", "Kafka"), ("DW", "disease\nworker"), ("N", "notification-\nservice"), ("H", "messaging\nhub")],
  [("m", "C", "DA", "POST /diagnoses"), ("s", "DA", "inference pool saturated"), ("s", "DA", "insert QUEUED + outbox (one tx)"),
   ("r", "DA", "C", "202 {diagnosis_id, status: queued}"), ("e", "DA", "KF", "disease.diagnosis.requested.v1"), ("e", "KF", "DW", "consume (key diagnosis_id)"),
   ("s", "DW", "PROCESSING → classify → DIAGNOSED"), ("s", "DW", "update + outbox (one tx)"), ("e", "DW", "KF", "disease.diagnosis.completed.v1"),
   ("e", "KF", "N", "consume (key user_id)"), ("s", "N", "dedupe on event id (BR-MSG-007)"), ("e", "N", "KF", "notification.notification.created.v1"),
   ("e", "KF", "H", "consume"), ("r", "H", "C", "WS notification frame"), ("m", "C", "DA", "GET /diagnoses/{id}"), ("r", "DA", "C", "result")],
  ["If the user is offline at step 14, the notification waits in the notification centre and the badge updates on reconnect.",
   "A worker crash between steps 7 and 8 leaves the event uncommitted; Kafka redelivers and processing repeats idempotently."]),
 ("SD-05", "Daily ingestion to price alert", "UC-MKT-01, UC-MKT-06", "events market.price.ingested.v1, market.ingestion.completed.v1, market.alert.triggered.v1",
  [("SC", "market\nscheduler"), ("AG", "AGMARKNET\nAPI"), ("MW", "market-data\nworker"), ("KF", "Kafka"), ("AE", "alert\nevaluator"), ("N", "notification-\nservice"), ("H", "messaging\nhub")],
  [("s", "SC", "06:30 IST, Redis leader lock (ADR-013)"), ("m", "SC", "MW", "start run (since last success)"),
   ("m", "MW", "AG", "fetch commodity × market"), ("r", "AG", "MW", "records"), ("s", "MW", "archive raw response"),
   ("s", "MW", "validate (BR-MKT-001) → quarantine bad"), ("s", "MW", "upsert on natural key (BR-MKT-002)"),
   ("e", "MW", "KF", "market.price.ingested.v1 per series"), ("e", "MW", "KF", "market.ingestion.completed.v1"),
   ("e", "KF", "AE", "consume price.ingested"), ("s", "AE", "crossing + 2% hysteresis (BR-MKT-004)"),
   ("e", "AE", "KF", "market.alert.triggered.v1"), ("e", "KF", "N", "consume"), ("e", "N", "KF", "notification.notification.created.v1"),
   ("e", "KF", "H", "consume → WS frame to user")],
  ["Source failure at step 3: retries with exponential backoff; after the limit the run is FAILED, an alert fires and the next run resumes from the last success.",
   "Replays (UC-MKT-02) run the same pipeline; unchanged records emit no events, so no duplicate alerts."]),
 ("SD-06", "Weekly forecast training and publication", "UC-MKT-07, UC-MKT-08", "gRPC GetSeries; event forecast.forecast.published.v1; API-09-006",
  [("FS", "forecast\nscheduler"), ("FW", "forecast\nworker"), ("MG", "market-data\n(gRPC)"), ("ML", "MLflow"), ("KF", "Kafka"), ("MR", "market-data\nread model"), ("C", "Web client")],
  [("s", "FS", "Sun 02:00 IST (BR-MKT-007)"), ("m", "FS", "FW", "train all series"), ("m", "FW", "MG", "GetSeries(stream)"), ("r", "MG", "FW", "weekly + monthly points"),
   ("s", "FW", "classify intermittent (BR-MKT-006)"), ("s", "FW", "rolling-origin backtests ≥ 8 folds"),
   ("s", "FW", "pick lowest MASE; < 1 else baseline"), ("s", "FW", "fit, forecast, 80/95% intervals"),
   ("m", "FW", "ML", "log run, metrics, artefacts"), ("e", "FW", "KF", "forecast.forecast.published.v1"),
   ("e", "KF", "MR", "consume → upsert forecasts_read"), ("m", "C", "MR", "GET /forecasts"), ("r", "MR", "C", "forecast + model + MASE + explanation")],
  ["A candidate that fails to fit is excluded and logged; if the whole run fails, the last published forecast remains with its date.",
   "Drift (rolling 4-week MAPE > backtest MAPE + 50%) triggers a single-series run through the same steps."]),
 ("SD-07", "Send a message with receipts", "UC-MSG-02, UC-MSG-03", "WebSocket frames send, ack, message, delivered, read, receipt; event messaging.message.sent.v1",
  [("S", "Sender\nclient"), ("HA", "hub\nreplica A"), ("DB", "agn_messaging"), ("RP", "Redis\npub/sub"), ("HB", "hub\nreplica B"), ("R", "Recipient\nclient"), ("KF", "Kafka")],
  [("m", "S", "HA", "send {client_message_id}"), ("s", "HA", "BR-MSG-001, 004, 006 via user_directory"),
   ("m", "HA", "DB", "insert msg (next seq) + outbox, one tx"), ("r", "DB", "HA", "message_id, seq 42"), ("r", "HA", "S", "ack {seq 42} → SENT"),
   ("m", "HA", "RP", "publish conv channel"), ("m", "RP", "HB", "deliver"), ("r", "HB", "R", "message frame"),
   ("m", "R", "HB", "delivered {up_to_seq 42}"), ("m", "HB", "DB", "receipt DELIVERED (forward only)"),
   ("m", "HB", "RP", "publish receipt"), ("m", "RP", "HA", "deliver"), ("r", "HA", "S", "receipt DELIVERED"),
   ("m", "R", "HB", "read {up_to_seq 42}"), ("r", "HA", "S", "receipt READ (same path)"),
   ("e", "HA", "KF", "messaging.message.sent.v1 (relay)"), ("n", "S", "KF", "offline recipients listed in event → notification-service → notification")],
  ["A retried send with the same client_message_id returns the original ack; the unique index (conversation_id, sender_id, client_message_id) prevents duplicates.",
   "On reconnect the client sends hello with last_seq per conversation; the hub replays missed messages in order."]),
 ("SD-08", "Find, contact and review a dealer", "UC-DLR-02, UC-DLR-04, UC-DLR-03", "API-12-001, 005, 007, API-13-002; gRPC HasDealerReplied; events dealer.inquiry.recorded.v1, dealer.review.created.v1",
  [("C", "Farmer\nclient"), ("DL", "dealer-\nservice"), ("M", "messaging-\nservice"), ("KF", "Kafka"), ("F", "forecasting-\nservice"), ("N", "notification-\nservice")],
  [("m", "C", "DL", "GET /dealers/search?radius=10"), ("s", "DL", "ST_DWithin + rank (BR-DLR-002)"), ("r", "DL", "C", "ranked dealers"),
   ("m", "C", "DL", "POST /dealers/{id}/inquiries"), ("e", "DL", "KF", "dealer.inquiry.recorded.v1"), ("e", "KF", "F", "demand_signals (BR-MKT-006)"),
   ("m", "C", "M", "POST /conversations {dealer}"), ("s", "M", "BR-MSG-001: farmer may start"), ("r", "M", "C", "conversation + dealer card"),
   ("n", "C", "N", "… dealer replies at least once …"), ("m", "C", "DL", "POST /dealers/{id}/reviews"),
   ("m", "DL", "M", "HasDealerReplied(farmer, dealer)"), ("r", "M", "DL", "true"), ("s", "DL", "one review per farmer (BR-DLR-003)"),
   ("r", "DL", "C", "201"), ("e", "DL", "KF", "dealer.review.created.v1"), ("e", "KF", "N", "notify dealer")],
  ["If HasDealerReplied fails or times out, the review is refused with a retry message (fail closed).",
   "Bayesian rating is recomputed in the same transaction as the review insert."]),
 ("SD-09", "Log in, refresh and detect token reuse", "UC-IDN-02", "API-02-002, API-02-003; BR-IDN-003, BR-IDN-006",
  [("C", "Web client"), ("G", "api-gateway"), ("I", "identity-\nservice"), ("RD", "Redis"), ("KF", "Kafka")],
  [("m", "C", "G", "POST /auth/login"), ("m", "G", "I", "forward (IP limit)"), ("m", "I", "RD", "check lockout counters"), ("s", "I", "verify Argon2id hash"),
   ("s", "I", "issue access 15 min + refresh family F1"), ("e", "I", "KF", "platform.audit.recorded.v1 (login)"), ("r", "I", "C", "tokens"),
   ("n", "C", "KF", "15 min later"), ("m", "C", "I", "POST /auth/refresh (R1)"), ("s", "I", "R1 valid → issue R2, mark R1 used"), ("r", "I", "C", "new tokens"),
   ("n", "C", "KF", "attacker replays stolen R1"), ("m", "C", "I", "POST /auth/refresh (R1)"), ("s", "I", "R1 already used → revoke family F1"),
   ("e", "I", "KF", "audit (token reuse)"), ("r", "I", "C", "401 IDN_TOKEN_REUSED")],
  ["Access tokens are validated by the gateway against the JWKS (API-02-007) without calling identity-service.",
   "Five failures in 15 minutes lock the account for 15 minutes (BR-IDN-006); the response is 423 IDN_ACCOUNT_LOCKED."]),
 ("SD-10", "Apply for and approve Dealer verification", "UC-IDN-04, UC-IDN-05", "API-02-009, API-02-012; event identity.verification.decided.v1",
  [("F", "Farmer\nclient"), ("MD", "media-service"), ("I", "identity-\nservice"), ("A", "Admin\nclient"), ("KF", "Kafka"), ("DL", "dealer-\nservice"), ("N", "notification-\nservice")],
  [("m", "F", "MD", "upload licence documents"), ("r", "MD", "F", "media_ids"), ("m", "F", "I", "POST /verifications {Dealer}"),
   ("s", "I", "check evidence (BR-IDN-005)"), ("r", "I", "F", "201 PENDING"), ("m", "A", "I", "GET /admin/verifications"),
   ("m", "I", "MD", "GetSignedUrl(docs)"), ("r", "I", "A", "queue + document links"), ("m", "A", "I", "decision approve, expiry date"),
   ("s", "I", "grant Dealer role + outbox"), ("e", "I", "KF", "identity.verification.decided.v1"), ("e", "KF", "DL", "create draft shop, verified"),
   ("e", "KF", "N", "notify applicant"), ("e", "I", "KF", "platform.audit.recorded.v1")],
  ["identity.role.changed.v1 is published in the same transaction; messaging-service and community-service update their replicas from it (ADR-015).",
   "Rejection follows the same path with decision rejected and a mandatory reason."]),
 ("SD-11", "Delete an account (fan-out)", "UC-IDN-08", "API-02-008; event identity.user.deleted.v1; BR-IDN-007",
  [("C", "Web client"), ("I", "identity-\nservice"), ("KF", "Kafka"), ("SV", "each consuming\nservice"), ("MD", "media-service")],
  [("m", "C", "I", "DELETE /users/me {password}"), ("s", "I", "verify password"), ("s", "I", "mark DELETED, revoke tokens, outbox"),
   ("r", "I", "C", "202"), ("e", "I", "KF", "identity.user.deleted.v1"), ("e", "KF", "SV", "consume (8 services)"),
   ("s", "SV", "delete or anonymise own data"), ("e", "KF", "MD", "consume"), ("s", "MD", "delete user's objects"),
   ("n", "C", "MD", "each consumer records the event id; completion within 7 days is monitored")],
  ["Consumers: profile, assistant, disease, community, dealer, messaging, notification and media services (AGN-DOC-05).",
   "Posts, comments and messages remain attributed to Deleted user; audit entries keep a pseudonymous ID for 1 year."]),
 ("SD-12", "Post held for moderation, then restored", "UC-COM-01, UC-COM-06, UC-COM-07", "API-11-001, 014, 015, 016; event community.content.moderated.v1",
  [("U", "Author\nclient"), ("CS", "community-\nservice"), ("R", "Reporter\nclients"), ("MO", "Moderator\nclient"), ("KF", "Kafka"), ("N", "notification-\nservice")],
  [("m", "U", "CS", "POST /posts (has link)"), ("s", "CS", "account < 7 days + link → HELD"), ("r", "CS", "U", "201 {status: held}"),
   ("m", "MO", "CS", "GET /moderation/queue"), ("m", "MO", "CS", "action restore"), ("s", "CS", "HELD → PUBLISHED"),
   ("e", "CS", "KF", "community.content.moderated.v1"), ("e", "KF", "N", "notify author"),
   ("n", "U", "N", "later: three distinct users report within 24 h"), ("m", "R", "CS", "POST /reports × 3"), ("s", "CS", "PUBLISHED → HIDDEN (BR-COM-005)"),
   ("m", "MO", "CS", "action hide + warn (BR-COM-006)"), ("e", "CS", "KF", "community.content.moderated.v1"), ("e", "KF", "N", "notify author")],
  ["identity-service also consumes community.content.moderated.v1 to apply suspensions on the sanction ladder."]),
 ("SD-13", "Promote and roll back the disease model", "UC-DIS-05", "API-08-008, 009, 010; event disease.model.promoted.v1",
  [("A", "Admin\nclient"), ("DA", "disease API"), ("ML", "MLflow\nregistry"), ("KF", "Kafka"), ("DW", "disease\nworkers")],
  [("m", "A", "DA", "GET /admin/disease-models"), ("m", "DA", "ML", "versions + metrics"), ("r", "DA", "A", "ACTIVE 1.1.0, CANDIDATE 1.2.0"),
   ("m", "A", "DA", "POST /1.2.0/promote"), ("s", "DA", "check BR-DIS-005 criteria"), ("m", "DA", "ML", "set alias active → 1.2.0"),
   ("e", "DA", "KF", "disease.model.promoted.v1"), ("e", "KF", "DW", "consume"), ("s", "DW", "load 1.2.0, warm up, switch"),
   ("e", "DA", "KF", "platform.audit.recorded.v1"), ("r", "DA", "A", "200 ACTIVE 1.2.0"),
   ("n", "A", "DW", "regression found"), ("m", "A", "DA", "POST /rollback"), ("m", "DA", "ML", "alias active → 1.1.0"),
   ("e", "DA", "KF", "disease.model.promoted.v1 (rollback)"), ("s", "DW", "switch back (kept on disk)")],
  ["If loading fails at step 9, the worker keeps serving the previous version and raises an alert; the API reports the mismatch."]),
]

# ---------------------------------------------------------------- state content
SMS = [
 ("ST-01", "Account", "account", {"ACTIVE": (0, 0), "LOCKED": (1, 1), "SUSPENDED": (2, 0), "DELETED": (3, 1)},
  [("ACTIVE", "LOCKED", "5 failures / 15 min"), ("LOCKED", "ACTIVE", "15 min elapsed"), ("ACTIVE", "SUSPENDED", "admin or sanction"),
   ("SUSPENDED", "ACTIVE", "reactivate"), ("ACTIVE", "DELETED", "user deletes"), ("SUSPENDED", "DELETED", "user deletes")], "ACTIVE", ["DELETED"],
  [["ACTIVE", "5 failed logins in 15 min", "LOCKED", "Reject logins with IDN_ACCOUNT_LOCKED", "BR-IDN-006"],
   ["LOCKED", "Lockout period ends", "ACTIVE", "Counter reset", "BR-IDN-006"],
   ["ACTIVE", "Administrator suspends or sanction ladder step", "SUSPENDED", "Revoke refresh tokens; set revocation key (AGN-DOC-20); publish identity.user.suspended.v1", "UC-IDN-07, BR-COM-006"],
   ["SUSPENDED", "Reactivate or suspension expires", "ACTIVE", "Publish identity.user.suspended.v1 (suspended=false)", "UC-IDN-07"],
   ["ACTIVE, SUSPENDED", "User confirms deletion", "DELETED", "Revoke refresh tokens; set revocation key; publish identity.user.deleted.v1", "UC-IDN-08, BR-IDN-007"]]),
 ("ST-02", "Verification application", "verification_application", {"PENDING": (0, 0), "APPROVED": (1, 0), "REJECTED": (1, 1), "EXPIRED": (2, 0)},
  [("PENDING", "APPROVED", "admin approves"), ("PENDING", "REJECTED", "admin rejects"), ("APPROVED", "EXPIRED", "licence expiry date")], "PENDING", ["REJECTED", "EXPIRED"],
  [["PENDING", "Administrator approves", "APPROVED", "Grant role; publish identity.verification.decided.v1 and identity.role.changed.v1", "UC-IDN-05"],
   ["PENDING", "Administrator rejects with reason", "REJECTED", "Notify; re-apply allowed after 7 days", "BR-IDN-005"],
   ["APPROVED", "Dealer licence expiry date passes", "EXPIRED", "verified = 0 in ranking; badge shows verification expired", "BR-DLR-004"]]),
 ("ST-03", "Message receipt (per recipient)", "message_receipt", {"SENT": (0, 0), "DELIVERED": (1, 0), "READ": (2, 0)},
  [("SENT", "DELIVERED", "delivered frame"), ("DELIVERED", "READ", "read frame"), ("SENT", "READ", "read before delivered")], "SENT", ["READ"],
  [["SENT", "Recipient client reports delivered up_to_seq ≥ seq", "DELIVERED", "participants.last_delivered_seq advanced; receipt frame to sender", "BR-MSG-005"],
   ["SENT, DELIVERED", "Recipient reports read up_to_seq ≥ seq", "READ", "Receipt frame to sender; unread count decremented", "BR-MSG-005"],
   ["any", "Receipt for a lower or equal state", "unchanged", "Ignored", "BR-MSG-005"]]),
 ("ST-04", "Message content", "message", {"ACTIVE": (0, 0), "EDITED": (1, 0), "DELETED": (2, 0)},
  [("ACTIVE", "EDITED", "edit ≤ 15 min"), ("EDITED", "EDITED", "edit ≤ 15 min"), ("ACTIVE", "DELETED", "delete-all ≤ 60 min"), ("EDITED", "DELETED", "")], "ACTIVE", ["DELETED"],
  [["ACTIVE, EDITED", "Sender edits within 15 minutes", "EDITED", "Keep edit history 90 days; message_updated frame", "BR-MSG-003"],
   ["ACTIVE, EDITED", "Sender deletes for everyone within 60 minutes", "DELETED", "Replace content with tombstone; message_updated frame", "BR-MSG-003"]]),
 ("ST-05", "Diagnosis", "diagnosis", {"RECEIVED": (0, 1), "QUEUED": (1, 0), "PROCESSING": (2, 0), "DIAGNOSED": (3, 0), "UNSURE": (3, 1), "HEALTHY": (3, 2), "REJECTED": (1, 2), "FAILED": (2, 2)},
  [("RECEIVED", "QUEUED", "pool busy"), ("RECEIVED", "PROCESSING", "sync path"), ("QUEUED", "PROCESSING", "worker picks up"),
   ("RECEIVED", "REJECTED", "quality / gate"), ("PROCESSING", "DIAGNOSED", "confident disease"), ("PROCESSING", "UNSURE", "below threshold"),
   ("PROCESSING", "HEALTHY", "healthy class"), ("PROCESSING", "FAILED", "error / timeout")], "RECEIVED", ["DIAGNOSED", "UNSURE", "HEALTHY", "REJECTED", "FAILED"],
  [["RECEIVED", "Quality check or leaf gate fails", "REJECTED", "422 with DIS_POOR_QUALITY or DIS_NOT_A_LEAF", "BR-DIS-002, 003"],
   ["RECEIVED", "Inference pool saturated", "QUEUED", "202; publish disease.diagnosis.requested.v1", "FR-DIS-010"],
   ["PROCESSING", "Top-1 ≥ 0.60 and margin ≥ 0.15, disease class", "DIAGNOSED", "Retrieve guidance", "BR-DIS-003"],
   ["PROCESSING", "Top-1 < 0.60 or margin < 0.15", "UNSURE", "Offer expert", "BR-DIS-003"],
   ["PROCESSING", "Confident healthy class", "HEALTHY", "General care guidance", "UC-DIS-01"],
   ["PROCESSING", "Model error or timeout after retries", "FAILED", "Notify user to retry", "NFR-PLT-REL-002"],
   ["DIAGNOSED, UNSURE, HEALTHY (queued path)", "Completion committed", "same", "Publish disease.diagnosis.completed.v1", "SD-04"]]),
 ("ST-06", "Disease model version", "disease_model_version", {"REGISTERED": (0, 0), "CANDIDATE": (1, 0), "REFUSED": (1, 1), "ACTIVE": (2, 0), "PREVIOUS": (3, 0), "ARCHIVED": (3, 1)},
  [("REGISTERED", "CANDIDATE", "evaluation report"), ("CANDIDATE", "REFUSED", "criteria fail"), ("CANDIDATE", "ACTIVE", "promote"),
   ("ACTIVE", "PREVIOUS", "newer promoted"), ("PREVIOUS", "ACTIVE", "rollback"), ("PREVIOUS", "ARCHIVED", "> 2 previous")], "REGISTERED", ["REFUSED", "ARCHIVED"],
  [["REGISTERED", "Evaluation report attached", "CANDIDATE", "Metrics visible to Administrator", "UC-DIS-05"],
   ["CANDIDATE", "Promotion criteria met", "ACTIVE", "Publish disease.model.promoted.v1", "BR-DIS-005"],
   ["CANDIDATE", "Promotion criteria not met", "REFUSED", "DIS_PROMOTION_REFUSED", "BR-DIS-005"],
   ["ACTIVE", "Another version promoted", "PREVIOUS", "Kept on disk", "BR-DIS-005"],
   ["PREVIOUS", "Rollback", "ACTIVE", "Publish disease.model.promoted.v1 (rollback)", "FR-DIS-011"],
   ["PREVIOUS", "More than two previous versions", "ARCHIVED", "Removed from local store", "BR-DIS-005"]]),
 ("ST-07", "Knowledge document", "knowledge_document", {"UPLOADED": (0, 0), "INDEXING": (1, 0), "INDEXED": (2, 0), "FAILED": (1, 1), "RETIRED": (3, 0)},
  [("UPLOADED", "INDEXING", "worker starts"), ("INDEXING", "INDEXED", "chunks + vectors"), ("INDEXING", "FAILED", "error"), ("FAILED", "INDEXING", "retry"),
   ("INDEXED", "RETIRED", "admin retires")], "UPLOADED", ["RETIRED"],
  [["UPLOADED", "knowledge.document.added.v1 consumed", "INDEXING", "Chunk, embed, write tsvector and vectors", "UC-AST-05"],
   ["INDEXING", "Index written", "INDEXED", "Publish knowledge.document.indexed.v1", "FR-AST-011"],
   ["INDEXING", "Error", "FAILED", "Error recorded; retry available", "UC-AST-05"],
   ["INDEXED", "Administrator retires", "RETIRED", "Remove from search; publish knowledge.document.retired.v1", "BR-AST-005"]]),
 ("ST-08", "Ingestion run", "ingestion_run", {"CREATED": (0, 0), "RUNNING": (1, 0), "SUCCEEDED": (2, 0), "PARTIAL": (2, 1), "FAILED": (2, 2)},
  [("CREATED", "RUNNING", "lock acquired"), ("RUNNING", "SUCCEEDED", "all chunks ok"), ("RUNNING", "PARTIAL", "some chunks failed"),
   ("RUNNING", "FAILED", "source down after retries"), ("PARTIAL", "RUNNING", "resume")], "CREATED", ["SUCCEEDED", "FAILED"],
  [["CREATED", "Scheduler or replay starts; leader lock held", "RUNNING", "—", "ADR-013"],
   ["RUNNING", "All chunks processed", "SUCCEEDED", "Publish market.ingestion.completed.v1", "UC-MKT-01"],
   ["RUNNING", "Some chunks failed after retries", "PARTIAL", "Publish market.ingestion.completed.v1 (status partial); resumable", "UC-MKT-02"],
   ["RUNNING", "Source unavailable after retry budget", "FAILED", "Alert; next run resumes from last success", "UC-MKT-01"]]),
 ("ST-09", "Price alert", "price_alert", {"ARMED": (0, 0), "TRIGGERED": (1, 0), "EXPIRED": (1, 1), "DELETED": (2, 1)},
  [("ARMED", "TRIGGERED", "price crosses"), ("TRIGGERED", "ARMED", "back past 2%"), ("ARMED", "EXPIRED", "90 days"), ("EXPIRED", "ARMED", "renew"),
   ("TRIGGERED", "EXPIRED", "90 days"), ("EXPIRED", "DELETED", "user deletes")], "ARMED", ["DELETED"],
  [["ARMED", "New modal price on the alert side", "TRIGGERED", "Publish market.alert.triggered.v1", "BR-MKT-004"],
   ["TRIGGERED", "Price moves back past threshold by 2%", "ARMED", "—", "BR-MKT-004"],
   ["ARMED, TRIGGERED", "90 days without renewal", "EXPIRED", "Notification offers renewal", "BR-MKT-004"],
   ["any", "User deletes", "DELETED", "—", "FR-MKT-008"]]),
 ("ST-10", "Forecast (per series)", "forecast", {"PENDING": (0, 0), "BACKTESTING": (1, 0), "PUBLISHED": (2, 0), "BASELINE": (2, 1), "FAILED": (1, 1), "OUTDATED": (3, 0)},
  [("PENDING", "BACKTESTING", "run starts"), ("BACKTESTING", "PUBLISHED", "MASE < 1"), ("BACKTESTING", "BASELINE", "none beats naive"),
   ("BACKTESTING", "FAILED", "run fails"), ("PUBLISHED", "OUTDATED", "14 days old"), ("BASELINE", "OUTDATED", "14 days old")], "PENDING", ["FAILED"],
  [["BACKTESTING", "Best candidate MASE < 1", "PUBLISHED", "Publish forecast.forecast.published.v1", "BR-MKT-005"],
   ["BACKTESTING", "No candidate beats seasonal naive", "BASELINE", "Publish with baseline = true", "BR-MKT-005"],
   ["BACKTESTING", "Run fails", "FAILED", "Previous forecast stays visible with its date", "UC-MKT-07"],
   ["PUBLISHED, BASELINE", "Not refreshed for 14 days", "OUTDATED", "UI marks outdated", "BR-MKT-005"]]),
 ("ST-11", "Community content", "community_content", {"PUBLISHED": (1, 0), "HELD": (0, 1), "HIDDEN": (2, 1), "DELETED": (3, 0)},
  [("HELD", "PUBLISHED", "moderator restores"), ("PUBLISHED", "HIDDEN", "3 reports / moderator"), ("HIDDEN", "PUBLISHED", "restore"),
   ("PUBLISHED", "DELETED", "author deletes"), ("HELD", "HIDDEN", "moderator hides")], "HELD", ["DELETED"],
  [["(create)", "Blocked term, or link from account < 7 days", "HELD", "Add to moderation queue", "BR-COM-005"],
   ["(create)", "Otherwise", "PUBLISHED", "Visible in feeds", "UC-COM-01"],
   ["PUBLISHED", "3 distinct reports in 24 h, or moderator hides", "HIDDEN", "Publish community.content.moderated.v1", "BR-COM-005, UC-COM-07"],
   ["HELD, HIDDEN", "Moderator restores", "PUBLISHED", "Publish community.content.moderated.v1", "UC-COM-07"],
   ["PUBLISHED", "Author deletes", "DELETED", "Placeholder if it has replies", "BR-COM-003"]]),
 ("ST-12", "Outbox record and consumed event", "outbox_record", {"PENDING": (0, 0), "PUBLISHED": (1, 0), "RECEIVED": (0, 1), "PROCESSED": (1, 1), "RETRYING": (2, 1), "DEAD_LETTERED": (3, 1)},
  [("PENDING", "PUBLISHED", "relay sends, broker acks"), ("RECEIVED", "PROCESSED", "effect + id in one tx"), ("RECEIVED", "RETRYING", "transient error"),
   ("RETRYING", "PROCESSED", "succeeds"), ("RETRYING", "DEAD_LETTERED", "retries exhausted")], "PENDING", ["PUBLISHED", "PROCESSED", "DEAD_LETTERED"],
  [["PENDING (outbox)", "Relay publishes and Kafka acknowledges", "PUBLISHED", "Row marked published; pruned after 7 days", "ADR-005"],
   ["RECEIVED (consumer)", "Effect and event id committed together", "PROCESSED", "Offset committed", "NFR-PLT-REL-001"],
   ["RECEIVED", "Transient failure", "RETRYING", "Exponential backoff", "NFR-PLT-REL-002"],
   ["RETRYING", "Retry budget exhausted", "DEAD_LETTERED", "Sent to &lt;topic&gt;.dlt; alert raised", "AGN-DOC-19"],
   ["RECEIVED", "Event id already processed", "PROCESSED", "Skipped (duplicate)", "ADR-005"]]),
]

# consistency: diagram states equal registry enums (ST-12 spans two enums)
for sid, title, ent, states, *_ in SMS:
    want = STATES[ent] + (STATES["consumed_event"] if ent == "outbox_record" else [])
    assert set(states) == set(want), (sid, set(states) ^ set(want))
for s in SEQS:
    for st in s[5]:
        pass

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(SEQS)} sequence diagrams and {len(SMS)} state machines"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Payload labels use wire values (lower_snake_case); ST-03 realised as participant watermarks (AGN-DOC-08)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "ST-01: suspension, deletion and logout set the access-token revocation key (AGN-DOC-20)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document shows how services cooperate at run time to carry out the use cases of AGN-DOC-03, using the "
            "contracts of AGN-DOC-06, and defines the life cycle of every stateful entity. State names here are the exact "
            "enum values used in the database design (AGN-DOC-09)."),
          H2("1.3 Notation"),
          T(["Element", "Meaning"],
            [["Solid arrow, filled head", "Synchronous call (REST, gRPC or WebSocket frame)"],
             ["Dashed grey arrow, open head", "Response or return"],
             ["Dashed blue arrow, open head", "Asynchronous event through Kafka (via transactional outbox)"],
             ["Self-loop", "Work inside one participant"],
             ["Shaded note", "Condition, alternative ([alt]) or elapsed time"],
             ["State box (brown)", "Final state"]],
            [0.3, 0.7]),
          NOTE("All client calls pass through api-gateway (JWT validation, rate limits, request ID). The gateway is drawn "
               "only where it matters to the flow.", "Convention"),
          PageBreak()]

story += [H1("2. Sequence Diagrams"),
          T(["ID", "Flow", "Use cases"], [[s[0], s[1], s[2]] for s in SEQS], [0.1, 0.5, 0.4]),
          PageBreak()]
for i, (sid, title, ucs, contracts, parts, steps, notes) in enumerate(SEQS):
    story += [H2(f"2.{i + 1} {sid} — {title}"),
              P(f"<b>Use cases:</b> {ucs} &nbsp;·&nbsp; <b>Contracts:</b> {contracts}", "small"), SP(4),
              Fig(seq(parts, steps), f"Figure {sid}")]
    story += B(notes)
    story += [PageBreak()]

story += [H1("3. State Machines"),
          T(["ID", "Entity", "Enum (AGN-DOC-09)", "States"], [[s[0], s[1], s[2], ", ".join(s[3])] for s in SMS], [0.1, 0.25, 0.22, 0.43])]
for i, (sid, title, ent, states, trans, init, finals, table) in enumerate(SMS):
    block = [H2(f"3.{i + 1} {sid} — {title}"),
             Fig(statemachine(states, trans, init, finals), f"Figure {sid}"),
             P(" &nbsp; ".join(f"<font color='#2F5D8A'><b>{k}</b></font> {a} → {b}: {lab or 'as above'}" for k, (a, b, lab) in enumerate(trans, 1)), "small"), SP(4),
             T(["From", "Event / guard", "To", "Effect", "Rule / ref"], table, [0.15, 0.28, 0.15, 0.27, 0.15])]
    story += [KeepTogether(block), SP(10)]

story += [PageBreak(), H1("4. Coverage"),
          T(["Use case", "Shown in"],
            [["UC-AST-01, 02", "SD-01, SD-02"], ["UC-DIS-01", "SD-03, SD-04, ST-05"], ["UC-DIS-05", "SD-13, ST-06"],
             ["UC-MKT-01, 06", "SD-05, ST-08, ST-09"], ["UC-MKT-07, 08", "SD-06, ST-10"], ["UC-MSG-02, 03, 05", "SD-07, ST-03, ST-04"],
             ["UC-DLR-02, 03, 04", "SD-08"], ["UC-IDN-02", "SD-09, ST-01"], ["UC-IDN-04, 05", "SD-10, ST-02"],
             ["UC-IDN-08", "SD-11, ST-01"], ["UC-COM-01, 06, 07", "SD-12, ST-11"], ["UC-AST-05", "ST-07"],
             ["All event-driven flows", "ST-12"]],
            [0.35, 0.65]),
          P("Event names used in this document: " + str(len({e for s in SEQS for st in s[5] for e in EVENTS if e in str(st)})) +
            f" of the {len(EVENTS)} events in AGN-DOC-05 and AGN-DOC-06; the remainder follow the same outbox and consumer pattern shown in SD-04.", "small"),
          H1("5. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-SEQ-01", "Generate-then-translate versus direct Indic generation for assistant answers (SD-01)", "AGN-DOC-14"],
             ["OQ-SEQ-02", "Whether ingestion fetches per commodity × market or per commodity × state, given API limits", "AGN-DOC-17"]],
            [0.13, 0.62, 0.25])]

if MAIN:
    build(doc, story)
    print("ok")
