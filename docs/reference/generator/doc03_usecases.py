import sys, math
from agn_style import *
from registry import br
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Ellipse, Circle, Group
from reportlab.platypus import Flowable

OUT = sys.argv[1]
doc = AGNDoc(OUT, "AGN-DOC-03", "Use Case Model", "1.1", "20 December 2026", "Baseline")


# ---------------------------------------------------------------- diagrams
def actor(d, x, y, name, colr=EARTH):
    d.add(Circle(x, y + 22, 5, fillColor=colors.white, strokeColor=colr, strokeWidth=1))
    d.add(Line(x, y + 17, x, y + 6, strokeColor=colr, strokeWidth=1))
    d.add(Line(x - 7, y + 13, x + 7, y + 13, strokeColor=colr, strokeWidth=1))
    d.add(Line(x, y + 6, x - 6, y - 2, strokeColor=colr, strokeWidth=1))
    d.add(Line(x, y + 6, x + 6, y - 2, strokeColor=colr, strokeWidth=1))
    for i, part in enumerate(name.split("\n")):
        d.add(String(x, y - 11 - i*8, part, fontName="Sans", fontSize=6.6, fillColor=INK, textAnchor="middle"))


def uc_diagram(title, ucs, left, right, links):
    """ucs: list of (id, label); left/right: actor names; links: (actor, uc_id)."""
    W = 480
    n = len(ucs)
    rows = math.ceil(n / 2) if n > 5 else n
    cols = 2 if n > 5 else 1
    H = max(rows * 34 + 46, 150)
    d = Drawing(W, H)
    bx, bw = 88, 304
    d.add(Rect(bx, 6, bw, H - 12, fillColor=colors.HexColor("#F7FAF8"), strokeColor=GREEN, strokeWidth=1.1))
    d.add(String(bx + bw/2, H - 20, title, fontName="Sans-Bold", fontSize=8, fillColor=GREEN, textAnchor="middle"))
    pos = {}
    ew = 136 if cols == 2 else 220
    sides = {u: set() for u, _ in ucs}
    for a, u in links:
        sides[u].add("L" if a in left else "R")
    rank = lambda u: 0 if sides[u[0]] == {"L"} else (1 if len(sides[u[0]]) == 2 else 2)
    ucs = sorted(ucs, key=rank)
    ovals = []
    for i, (uid, lab) in enumerate(ucs):
        c = i // rows if cols == 2 else 0
        r = i % rows if cols == 2 else i
        cx = bx + (bw/4 + c*bw/2 if cols == 2 else bw/2)
        cy = H - 46 - r*34
        g = Group()
        g.add(Ellipse(cx, cy, ew/2, 13, fillColor=GREEN_L, strokeColor=GREEN, strokeWidth=0.8))
        g.add(String(cx, cy + 2, uid, fontName="Sans-Bold", fontSize=6, fillColor=GREEN, textAnchor="middle"))
        g.add(String(cx, cy - 6, lab, fontName="Sans", fontSize=6.2, fillColor=INK, textAnchor="middle"))
        ovals.append(g)
        pos[uid] = (cx, cy, c)
    apos = {}
    for side, names in (("L", left), ("R", right)):
        k = len(names)
        for j, a in enumerate(names):
            x = 38 if side == "L" else W - 38
            y = H/2 + ((k - 1)/2 - j) * min(60, (H - 40)/max(k, 1)) - 8
            actor(d, x, y, a, EARTH if side == "L" else GREY)
            apos[a] = (x, y + 10, side)
    for a, u in links:
        ax, ay, side = apos[a]
        cx, cy, c = pos[u]
        ex = cx - ew/2 if side == "L" else cx + ew/2
        ln = Line(ax + (10 if side == "L" else -10), ay, ex, cy, strokeColor=GREY, strokeWidth=0.5)
        d.add(ln)
    for g in ovals:
        d.add(g)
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


# ---------------------------------------------------------------- spec renderer
LBL = ParagraphStyle("lbl", parent=S["cellb"], textColor=GREEN)


def spec(u):
    total = A4[0] - 40*mm
    def lines(xs, numbered=False):
        if not xs: return Paragraph("None.", S["cell"])
        out = []
        for i, x in enumerate(xs):
            out.append(Paragraph((f"{i+1}. " if numbered else "") + x, S["cell"]))
        return out
    rows = [
        [Paragraph(f"{u['id']} — {u['name']}", ParagraphStyle("uh", parent=S["th"], fontSize=9)), ""],
        [Paragraph("Primary actor", LBL), Paragraph(u["actor"], S["cell"])],
        [Paragraph("Secondary actors", LBL), Paragraph(u.get("sec", "None"), S["cell"])],
        [Paragraph("Priority / requirements", LBL), Paragraph(f"{u['pri']} · {u['fr']}", S["cell"])],
        [Paragraph("Business rules", LBL), Paragraph(br(*u["br"]) if u["br"] else "None", S["cell"])],
        [Paragraph("Preconditions", LBL), lines(u["pre"])],
        [Paragraph("Trigger", LBL), Paragraph(u["trig"], S["cell"])],
        [Paragraph("Main success flow", LBL), lines(u["main"], True)],
        [Paragraph("Alternate flows", LBL), lines(u.get("alt", []))],
        [Paragraph("Exception flows", LBL), lines(u.get("exc", []))],
        [Paragraph("Postconditions", LBL), lines(u["post"])],
    ]
    t = Table(rows, colWidths=[0.22*total, 0.78*total])
    t.setStyle(TableStyle([
        ("SPAN", (0, 0), (1, 0)), ("BACKGROUND", (0, 0), (1, 0), GREEN),
        ("BACKGROUND", (0, 1), (0, -1), GREEN_L), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.6, RULE), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
    return [KeepTogether([t]), SP(10)]


# ---------------------------------------------------------------- use case data
F, E, D, MO, AD, SY = "Farmer", "Agricultural Expert", "Dealer", "Moderator", "Administrator", "System (scheduler)"
U = "Any registered user"

MODS = []

# M0 -------------------------------------------------------------------------
IDN = [
 dict(id="UC-IDN-01", name="Register account", actor="Visitor", pri="M", fr="FR-IDN-001, FR-IDN-004, FR-IDN-005",
      br=["BR-IDN-001", "BR-IDN-002"], pre=["Visitor is not logged in."], trig="Visitor chooses Register.",
      main=["Visitor selects preferred language; the UI switches immediately.",
            "Visitor enters name, mobile number or email, and password.",
            "System validates format, password policy and uniqueness.",
            "System creates the account with the Farmer role and an empty profile.",
            "Visitor enters state, district and crops grown (optional location).",
            "System saves the profile and logs the visitor in."],
      alt=["5a. Visitor skips profile details: account is created; the home screen prompts to complete the profile later."],
      exc=["3a. Mobile or email already registered: System refuses and offers login or password reset.",
           "3b. Password fails policy: System shows the specific rule that failed."],
      post=["Account exists with role Farmer; audit entry written; user is logged in."]),
 dict(id="UC-IDN-02", name="Log in and maintain session", actor=U, pri="M", fr="FR-IDN-002, FR-IDN-009",
      br=["BR-IDN-003", "BR-IDN-006"], pre=["Account exists and is not suspended."], trig="User submits credentials, or the client's access token expires.",
      main=["User enters mobile/email and password.", "System verifies credentials.",
            "System issues an access token and a refresh token.",
            "When the access token expires, the client presents the refresh token.",
            "System rotates the refresh token and issues a new access token."],
      alt=["User logs out: System revokes the refresh token; client discards tokens."],
      exc=["2a. Wrong credentials: generic error; failed-attempt counter increases; after the limit the account is locked for the lockout period.",
           "2b. Account suspended: login refused with reason.",
           "5a. Refresh token reused after rotation: System revokes the whole token family and forces re-login."],
      post=["Valid session, or session ended; login events audited."]),
 dict(id="UC-IDN-03", name="Manage profile and language", actor=U, pri="M", fr="FR-IDN-004, FR-IDN-005",
      br=[], pre=["User is logged in."], trig="User opens Profile.",
      main=["System shows current profile.", "User edits fields (language, district, location, crops, land size).",
            "System validates and saves.", "System publishes a profile-updated event so other services refresh cached preferences."],
      alt=["2a. User changes only language: UI, assistant, guidance and notifications switch to the new language."],
      exc=["3a. Crop not in catalogue: System rejects that value."],
      post=["Profile updated; dependent services use new preferences."]),
 dict(id="UC-IDN-04", name="Apply for Expert or Dealer verification", actor=F, pri="M", fr="FR-IDN-003, FR-DLR-002",
      br=["BR-IDN-005", "BR-DLR-004"], pre=["User is logged in as Farmer.", "No pending application exists."], trig="User chooses Become an Expert or Register my Shop.",
      main=["User selects the role applied for.", "System shows required evidence for that role.",
            "User enters details and uploads documents (qualification or trade licence).",
            "System validates files and stores them privately.", "System creates the application with status Pending and notifies Administrators."],
      exc=["4a. File invalid or too large: rejected with reason.", "1a. Pending application already exists: System shows its status instead."],
      post=["Application Pending; Administrators notified."]),
 dict(id="UC-IDN-05", name="Review verification application", actor=AD, sec="Applicant (notified)", pri="M", fr="FR-IDN-003, FR-DLR-002",
      br=["BR-IDN-005", "BR-DLR-004", "BR-PLT-002"], pre=["Administrator logged in.", "Application Pending."], trig="Administrator opens the verification queue.",
      main=["System lists pending applications oldest first.", "Administrator opens an application and its documents.",
            "Administrator approves.", "System grants the role (Expert, or Dealer with a draft shop profile).",
            "System notifies the applicant and writes an audit entry."],
      alt=["3a. Administrator rejects with a mandatory reason: status Rejected; applicant notified; may re-apply."],
      post=["Application decided; role granted or not; audit entry written."]),
 dict(id="UC-IDN-06", name="Reset forgotten password", actor="Visitor", pri="S", fr="FR-IDN-007",
      br=["BR-IDN-004", "BR-IDN-002"], pre=["Account exists."], trig="Visitor chooses Forgot password.",
      main=["Visitor enters mobile or email.", "System creates a single-use reset token and delivers it (development mail catcher in local runs).",
            "Visitor opens the reset link and sets a new password.", "System validates policy, updates password, revokes all refresh tokens."],
      exc=["1a. Unknown identifier: System shows the same confirmation message (no account enumeration).",
           "3a. Token expired or used: System refuses and offers to send a new one."],
      post=["Password changed; all sessions ended."]),
 dict(id="UC-IDN-07", name="Manage roles and suspensions", actor=AD, pri="M", fr="FR-IDN-006, FR-IDN-009, FR-IDN-010",
      br=["BR-PLT-002"], pre=["Administrator logged in."], trig="Administrator searches for a user.",
      main=["Administrator finds the user.", "Administrator assigns or removes Moderator, or suspends / reactivates the account with a reason.",
            "System applies the change; a suspension revokes all tokens immediately.", "System writes an audit entry and notifies the user."],
      exc=["2a. Administrator tries to suspend their own account: refused."],
      post=["Role or status changed; audited."]),
 dict(id="UC-IDN-08", name="Delete own account", actor=U, pri="S", fr="FR-IDN-008",
      br=["BR-IDN-007"], pre=["User logged in."], trig="User chooses Delete account.",
      main=["System explains what is deleted and what is anonymised.", "User re-enters password to confirm.",
            "System marks the account deleted, revokes tokens and publishes a user-deleted event.",
            "Each service removes or anonymises that user's data asynchronously."],
      exc=["2a. Wrong password: deletion refused."],
      post=["User cannot log in; personal data removed; public content shows Deleted user."]),
]
MODS.append(("M0 — Identity, Profiles and Platform", "IDN", IDN,
             ["Visitor", F, E], [AD],
             [("Visitor", "UC-IDN-01"), ("Visitor", "UC-IDN-06"), (F, "UC-IDN-02"), (F, "UC-IDN-03"), (F, "UC-IDN-04"),
              (F, "UC-IDN-08"), (E, "UC-IDN-02"), (AD, "UC-IDN-05"), (AD, "UC-IDN-07")]))

# M1 -------------------------------------------------------------------------
AST = [
 dict(id="UC-AST-01", name="Ask the assistant in text", actor=U, sec="knowledge-service, llm-inference-service", pri="M",
      fr="FR-AST-001, 003, 004, 005, 006, 007, 009", br=["BR-AST-001", "BR-AST-002", "BR-AST-003", "BR-AST-004", "BR-AST-006", "BR-PLT-001", "BR-MSG-008"],
      pre=["User logged in."], trig="User types a question and sends it.",
      main=["System detects the question's language.", "System rewrites the question using recent session turns and the user's crops, district and season.",
            "System retrieves passages by keyword and vector search and reranks them.",
            "System checks the safety policy.", "System generates an answer from the top passages only, in the user's language, streaming it to the client.",
            "System verifies that each factual statement is supported by a cited passage.",
            "Client shows the answer with source citations and a Listen button."],
      alt=["3a. Relevance below threshold: System replies that it has no reliable answer and offers Ask an expert (extends UC-MSG-01).",
           "4a. Question concerns restricted pesticides or excessive dosage: System returns the safety response with citation.",
           "6a. A statement lacks support: System removes it, or regenerates once; if still unsupported, falls back as in 3a."],
      exc=["5a. LLM unavailable or times out: System returns the retrieved source passages with a notice that a summary is unavailable.",
           "Any step: rate limit exceeded: System asks the user to wait."],
      post=["Question, answer, sources and model version stored in the session."]),
 dict(id="UC-AST-02", name="Ask the assistant by voice", actor=U, sec="speech-language-service", pri="M",
      fr="FR-AST-002, FR-VOX-001, 002, 004, 006, 007", br=["BR-VOX-001", "BR-VOX-002", "BR-VOX-003"],
      pre=["User logged in; microphone permission granted."], trig="User holds the microphone button and speaks.",
      main=["Client records audio and uploads it.", "System transcribes speech (includes UC-VOX-01).",
            "Client shows the transcript.", "Flow continues as UC-AST-01 from step 1.",
            "System synthesises speech for the answer (includes UC-VOX-03) and the client plays it."],
      alt=["3a. Transcription confidence low: user confirms or edits the transcript before it is sent."],
      exc=["2a. Speech service unavailable: System asks the user to type instead.", "5a. Speech synthesis fails: answer shown as text only."],
      post=["As UC-AST-01, plus the audio reference stored."]),
 dict(id="UC-AST-03", name="Ask about live prices or my diagnoses", actor=F, sec="market-data-service, disease-service", pri="S",
      fr="FR-AST-008", br=["BR-MKT-003"], pre=["User logged in."], trig="User asks a question that needs live platform data.",
      main=["System classifies the question as needing a tool.", "System calls the market or disease service with extracted parameters (commodity, market, date).",
            "System composes the answer from the tool result, stating date and source."],
      alt=["2a. Parameters ambiguous (for example market not named): System asks a clarifying question, using the profile district as default suggestion."],
      exc=["2b. Data stale: answer includes the staleness notice.", "2c. Tool call fails: System says the data is temporarily unavailable."],
      post=["Answer stored with the tool call record."]),
 dict(id="UC-AST-04", name="Rate an answer", actor=U, pri="S", fr="FR-AST-010", br=[],
      pre=["An answer exists in the user's session."], trig="User taps helpful or not helpful.",
      main=["User selects a rating and optional reason.", "System stores the rating with answer, sources and model version."],
      post=["Rating available for evaluation and expert review."]),
 dict(id="UC-AST-05", name="Manage knowledge corpus", actor=AD, sec="knowledge-service", pri="M", fr="FR-AST-011",
      br=["BR-AST-005", "BR-PLT-002"], pre=["Administrator logged in."], trig="Administrator uploads, re-indexes or retires a document.",
      main=["Administrator uploads a document with source, publisher, language, crops, publication date and licence.",
            "System checks admission criteria.", "System stores the file, publishes a document-added event and indexes it asynchronously.",
            "System reports indexing status (chunks, embeddings, time)."],
      alt=["1a. Retire: System marks the document retired and removes its chunks from search.",
           "1b. Re-index all after an embedding model change: System rebuilds the index in a new version and switches over when complete."],
      exc=["2a. Missing licence or unverified publisher: upload refused.", "3a. Indexing fails: document status Failed with error; retry available."],
      post=["Corpus version updated; audit entry written."]),
 dict(id="UC-AST-06", name="Review and correct an answer", actor=E, sec=AD, pri="C", fr="FR-AST-012",
      br=["BR-AST-005"], pre=["Expert logged in; low-rated answers exist."], trig="Expert opens the review queue.",
      main=["System lists low-rated answers with question, answer and sources.", "Expert writes a correction note with references.",
            "Administrator approves the correction as a corpus document (UC-AST-05)."],
      alt=["2a. Expert marks the answer correct: item closed."],
      post=["Correction becomes retrievable after indexing."]),
]
MODS.append(("M1 — Agricultural AI Assistant", "AST", AST, [F, E], [AD],
             [(F, "UC-AST-01"), (F, "UC-AST-02"), (F, "UC-AST-03"), (F, "UC-AST-04"), (E, "UC-AST-01"),
              (E, "UC-AST-06"), (AD, "UC-AST-05"), (AD, "UC-AST-06")]))

# M2 -------------------------------------------------------------------------
DIS = [
 dict(id="UC-DIS-01", name="Diagnose a leaf image", actor=F, sec="media-service, knowledge-service", pri="M",
      fr="FR-DIS-001 to 006, FR-DIS-010", br=["BR-DIS-001", "BR-DIS-002", "BR-DIS-003"],
      pre=["User logged in."], trig="User captures or uploads a leaf photo.",
      main=["Client compresses the image and uploads it with optional crop selection.",
            "System validates format and size, and checks resolution, blur and brightness.",
            "System runs the leaf gate.", "System classifies the image and calibrates confidence.",
            "Top confidence is above threshold: System returns top-3 classes with confidence.",
            "System retrieves cited treatment and prevention guidance in the user's language.",
            "System stores the diagnosis with model version."],
      alt=["5a. Confidence below threshold: result Unsure; System offers Share with an expert (UC-DIS-03).",
           "5b. Top class is Healthy: System shows healthy result with general care guidance.",
           "1a. Selected crop contradicts the predicted crop: System shows the prediction and notes the mismatch.",
           "Queue busy: System accepts the request and delivers the result as a notification."],
      exc=["2a. Quality check fails: specific retake guidance (too dark, blurred, too small).",
           "3a. Not a crop leaf: System says the photo is not a supported leaf.",
           "4a. Model unavailable: System accepts and queues; user notified when processed or after timeout."],
      post=["Diagnosis stored and visible in history."]),
 dict(id="UC-DIS-02", name="View diagnosis history", actor=F, pri="M", fr="FR-DIS-007", br=["BR-DIS-004"],
      pre=["User logged in."], trig="User opens My diagnoses.",
      main=["System lists diagnoses newest first with thumbnail, result, confidence and date.", "User opens one to see full details and guidance."],
      post=["None (read only)."]),
 dict(id="UC-DIS-03", name="Share a diagnosis with an expert", actor=F, sec=E, pri="M", fr="FR-DIS-008, FR-MSG-003",
      br=["BR-MSG-001", "BR-MSG-008"], pre=["A diagnosis exists."], trig="User taps Ask an expert on a diagnosis.",
      main=["System suggests verified experts for the crop and district.", "User chooses an expert or an existing conversation.",
            "System posts a diagnosis-share message with image, result and confidence (includes UC-MSG-02).",
            "Expert is notified."],
      post=["Conversation contains the diagnosis card."]),
 dict(id="UC-DIS-04", name="Confirm or correct a diagnosis", actor=E, sec=F, pri="S", fr="FR-DIS-009",
      br=["BR-DIS-004"], pre=["Diagnosis shared with the expert, or owned by the farmer."], trig="Expert or farmer selects Confirm or Correct.",
      main=["Actor confirms the result or selects the correct class with a note.", "System stores the label with actor role.",
            "If the farmer consented to training use, System adds the image to the labelled pool."],
      post=["Label stored; farmer notified of the expert's decision."]),
 dict(id="UC-DIS-05", name="Promote or roll back the disease model", actor=AD, sec="disease-service, MLflow registry", pri="M",
      fr="FR-DIS-011", br=["BR-DIS-005", "BR-PLT-002"], pre=["Administrator logged in.", "A candidate version is registered with evaluation report."],
      trig="Administrator opens Model versions.",
      main=["System shows current and candidate versions with evaluation metrics.", "Administrator promotes the candidate.",
            "System checks promotion criteria.", "disease-service loads the new version and switches traffic after warm-up.",
            "System records the change in the audit log."],
      alt=["2a. Roll back: Administrator selects the previous version; service switches without restarting other services."],
      exc=["3a. Criteria not met: promotion refused with the failed metric.", "4a. Load fails: service keeps the current version and raises an alert."],
      post=["Active model version changed or unchanged; audited."]),
]
MODS.append(("M2 — Crop Disease Detection", "DIS", DIS, [F, E], [AD],
             [(F, "UC-DIS-01"), (F, "UC-DIS-02"), (F, "UC-DIS-03"), (F, "UC-DIS-04"), (E, "UC-DIS-03"), (E, "UC-DIS-04"), (AD, "UC-DIS-05")]))

# M3 -------------------------------------------------------------------------
MKT = [
 dict(id="UC-MKT-01", name="Ingest daily market data", actor=SY, sec="AGMARKNET API", pri="M", fr="FR-MKT-001, 003, 004, 014",
      br=["BR-MKT-001", "BR-MKT-002", "BR-MKT-003"], pre=["In-scope commodities and markets configured."], trig="Daily schedule fires.",
      main=["System creates an ingestion run.", "System fetches records for each in-scope commodity and market since the last successful date.",
            "System stores raw responses in the archive.", "System validates each record; invalid records go to quarantine with reasons.",
            "System upserts valid records on the natural key.", "System publishes a prices-ingested event per series with new data.",
            "System closes the run with counts and duration."],
      alt=["2a. No trading data for a date (holiday): recorded as no-data, not as failure."],
      exc=["2b. Source unavailable: retried with backoff; after the limit the run is marked Failed and an alert raised; next run resumes from the last success.",
           "2c. Source schema changed: run halts for that source; records quarantined; alert raised."],
      post=["New records stored once; downstream alerts and forecasts triggered by events."]),
 dict(id="UC-MKT-02", name="Backfill or replay a date range", actor=AD, sec="market-data-service", pri="M", fr="FR-MKT-002, FR-MKT-015",
      br=["BR-MKT-002", "BR-PLT-002"], pre=["Administrator logged in."], trig="Administrator requests a backfill or replay.",
      main=["Administrator selects source, commodities, markets and date range.", "System creates a run and processes the range in chunks.",
            "System upserts records idempotently and reports progress.", "System writes an audit entry."],
      exc=["2a. A chunk fails: it is retried; the run reports partial completion and can be resumed."],
      post=["Range loaded with zero duplicates."]),
 dict(id="UC-MKT-03", name="View prices and history", actor=F, pri="M", fr="FR-MKT-005, 006, 014", br=["BR-MKT-003"],
      pre=["User logged in."], trig="User opens Market prices.",
      main=["System shows the user's crops with latest price in nearby markets, change versus previous day and week, and data date.",
            "User selects a commodity and market.", "System shows the history chart with daily, weekly or monthly aggregation."],
      alt=["3a. Series stale: stale badge with last update date."],
      post=["None (read only)."]),
 dict(id="UC-MKT-04", name="Compare markets", actor=F, pri="M", fr="FR-MKT-007", br=["BR-MKT-003"],
      pre=["User logged in."], trig="User chooses Compare markets for a commodity.",
      main=["System lists in-scope markets with latest price, date and distance from the user.", "User sorts by price or distance."],
      alt=["1a. User has no location: distance uses district centre or is hidden."],
      post=["None (read only)."]),
 dict(id="UC-MKT-05", name="Manage price alerts", actor=F, pri="M", fr="FR-MKT-008", br=["BR-MKT-004"],
      pre=["User logged in."], trig="User creates, edits or deletes an alert.",
      main=["User selects commodity, market, direction (above or below) and price.", "System validates against limits and saves the alert as Armed."],
      exc=["2a. Alert limit reached: refused with the limit."],
      post=["Alert stored and evaluated on future data (UC-MKT-06)."]),
 dict(id="UC-MKT-06", name="Evaluate price alerts", actor=SY, sec="notification-service", pri="M", fr="FR-MKT-008, FR-MSG-013",
      br=["BR-MKT-004", "BR-MSG-007"], pre=["Armed alerts exist."], trig="prices-ingested event received.",
      main=["System finds armed alerts for the series.", "For each alert whose condition is now met, System marks it Triggered and publishes an alert-triggered event.",
            "notification-service creates one notification for the user."],
      alt=["2a. Price moves back across the threshold: alert re-arms for the next crossing."],
      exc=["Event delivered twice: idempotent handling produces one notification."],
      post=["Exactly one notification per crossing."]),
 dict(id="UC-MKT-07", name="Train, select and publish forecasts", actor=SY, sec="forecasting-service, MLflow", pri="M",
      fr="FR-MKT-009 to 013, FR-MKT-016", br=["BR-MKT-005", "BR-MKT-006", "BR-MKT-007"], pre=["Series history available."],
      trig="Weekly schedule fires, or drift is detected.",
      main=["System builds weekly and monthly series from stored data.", "System classifies each arrival series as regular or intermittent.",
            "System runs rolling-origin backtests for all candidate models of that series type.",
            "System selects the model with the lowest backtest MASE.",
            "System fits the selected model on full history and produces forecasts with 80% and 95% intervals.",
            "System records the run, metrics and artefacts in MLflow and publishes a forecast-published event."],
      alt=["4a. No candidate beats seasonal naive: System publishes seasonal naive, flagged as baseline."],
      exc=["3a. A candidate fails to fit: it is excluded and the error logged.", "Run fails entirely: last published forecast remains, marked with its date."],
      post=["Current forecast and selection report stored per series."]),
 dict(id="UC-MKT-08", name="View forecast", actor=F, pri="M", fr="FR-MKT-009, FR-MKT-011, FR-MKT-012", br=["BR-MKT-005"],
      pre=["Forecast published for the series."], trig="User opens the Forecast tab of a commodity and market.",
      main=["System shows the forecast with intervals, model used, training date, backtest accuracy and a plain-language explanation.",
            "User switches between price and arrivals, and weekly and monthly horizon."],
      alt=["1a. Forecast is the baseline fallback: explanation says so."],
      post=["None (read only)."]),
]
MODS.append(("M3 — Market Intelligence and Forecasting", "MKT", MKT, [F, AD], [SY],
             [(F, "UC-MKT-03"), (F, "UC-MKT-04"), (F, "UC-MKT-05"), (F, "UC-MKT-08"), (AD, "UC-MKT-02"),
              (SY, "UC-MKT-01"), (SY, "UC-MKT-06"), (SY, "UC-MKT-07")]))

# M4 -------------------------------------------------------------------------
COM = [
 dict(id="UC-COM-01", name="Create a post", actor=U, sec="media-service", pri="M", fr="FR-COM-001, FR-COM-008, FR-COM-010",
      br=["BR-COM-001", "BR-COM-003", "BR-COM-005"], pre=["User logged in and not suspended."], trig="User chooses New post.",
      main=["User enters title, body, crop tags and language, and optionally attaches images.", "System validates limits and images.",
            "System checks blocked terms and links.", "System publishes the post and indexes it for search."],
      alt=["3a. Blocked term or link found: post saved as Held and added to the moderation queue; author informed.",
           "Later, author edits the post within the edit window (marked Edited), or deletes it (placeholder if it has replies)."],
      exc=["2a. Limits exceeded: specific error."],
      post=["Post visible in feeds, or held for moderation."]),
 dict(id="UC-COM-02", name="Comment and reply", actor=U, sec="notification-service", pri="M", fr="FR-COM-002, FR-COM-009",
      br=["BR-COM-001"], pre=["Post exists and is visible."], trig="User writes a comment or reply.",
      main=["User submits a comment on the post, or a reply to a top-level comment.", "System saves it and notifies the post or comment author."],
      exc=["1a. Reply to a reply: System attaches it to the top-level comment (one nesting level)."],
      post=["Comment visible; author notified."]),
 dict(id="UC-COM-03", name="Vote on content", actor=U, pri="M", fr="FR-COM-003", br=["BR-COM-002"],
      pre=["Content exists."], trig="User taps up or down.",
      main=["System records or changes the user's single vote.", "System updates the score."],
      alt=["1a. Same vote again: vote removed."], post=["Score reflects one vote per user."]),
 dict(id="UC-COM-04", name="Browse and search the community", actor=U, pri="M", fr="FR-COM-004, FR-COM-005", br=[],
      pre=["User logged in."], trig="User opens Community or searches.",
      main=["System shows the feed sorted by new, filtered to the user's language and crops by default.",
            "User changes sort or filters, or enters a search term.", "System returns results page by page with a cursor."],
      post=["None (read only)."]),
 dict(id="UC-COM-05", name="Verify an answer", actor=E, sec="notification-service", pri="M", fr="FR-COM-006, FR-COM-009",
      br=["BR-COM-004"], pre=["Expert logged in; comment exists on a post."], trig="Expert selects Verify on a comment.",
      main=["System checks the verification rule.", "System marks the comment Verified and pins it.", "System notifies the post author and the commenter."],
      exc=["1a. Expert is the comment author: refused."], post=["Verified badge visible to all."]),
 dict(id="UC-COM-06", name="Report content", actor=U, pri="M", fr="FR-COM-007, FR-MSG-012, FR-DLR-008",
      br=["BR-COM-005"], pre=["Content is visible to the user."], trig="User selects Report on a post, comment, message or dealer listing.",
      main=["User selects a reason and optional note.", "System records the report and adds the item to the moderation queue."],
      alt=["2a. Report threshold reached: item hidden automatically pending review."],
      exc=["1a. User already reported this item: refused."], post=["Report queued."]),
 dict(id="UC-COM-07", name="Moderate reported content", actor=MO, sec="Content author (notified)", pri="M", fr="FR-COM-007",
      br=["BR-COM-006", "BR-PLT-002"], pre=["Moderator logged in; queue not empty."], trig="Moderator opens the queue.",
      main=["System lists reported and held items with reasons and counts.", "Moderator opens an item with context.",
            "Moderator decides: dismiss, hide, or restore.", "Optionally Moderator applies a sanction per the ladder (warn, temporary suspension).",
            "System notifies the author and writes an audit entry."],
      post=["Item decided; sanction recorded."]),
 dict(id="UC-COM-08", name="Translate a post", actor=U, sec="speech-language-service", pri="S", fr="FR-COM-011, FR-VOX-003",
      br=[], pre=["Post language differs from user's language."], trig="User taps Translate.",
      main=["System translates title and body (includes UC-VOX-02), caching the result.", "Client shows the translation labelled Translated."],
      exc=["1a. Translation unavailable: original shown with notice."], post=["Translation cached per post and language."]),
]
MODS.append(("M4 — Farmer Community", "COM", COM, [F, E], [MO],
             [(F, "UC-COM-01"), (F, "UC-COM-02"), (F, "UC-COM-03"), (F, "UC-COM-04"), (F, "UC-COM-06"), (F, "UC-COM-08"),
              (E, "UC-COM-02"), (E, "UC-COM-05"), (MO, "UC-COM-07")]))

# M5 -------------------------------------------------------------------------
DLR = [
 dict(id="UC-DLR-01", name="Manage shop profile", actor=D, pri="M", fr="FR-DLR-001", br=["BR-DLR-004"],
      pre=["User has the Dealer role."], trig="Dealer opens My shop.",
      main=["Dealer edits shop name, categories, address, hours and photos.", "Dealer sets location by map pin or address.",
            "System geocodes or validates the point and saves the profile."],
      exc=["3a. Point outside India or far from stated district: System asks to confirm."], post=["Profile updated and searchable."]),
 dict(id="UC-DLR-02", name="Find nearby dealers", actor=F, pri="M", fr="FR-DLR-003, 004, 005", br=["BR-DLR-001", "BR-DLR-002"],
      pre=["User logged in."], trig="User opens Find dealers.",
      main=["System uses device location (with permission) or profile district centre.", "User picks category and radius.",
            "System runs the radius search and ranks results.", "Client shows list and map."],
      alt=["3a. No results: System suggests widening the radius up to the maximum."], post=["None (read only)."]),
 dict(id="UC-DLR-03", name="Review a dealer", actor=F, sec=D, pri="M", fr="FR-DLR-006, FR-DLR-009", br=["BR-DLR-003"],
      pre=["Farmer has had at least one conversation with the dealer."], trig="Farmer chooses Write review.",
      main=["Farmer gives a 1–5 rating and optional text.", "System checks eligibility and saves.", "System recomputes the dealer's rating and notifies the dealer."],
      alt=["Dealer replies publicly (Could)."], exc=["2a. Already reviewed: System offers to edit the existing review."],
      post=["Rating updated."]),
 dict(id="UC-DLR-04", name="Contact a dealer", actor=F, sec=D, pri="M", fr="FR-DLR-007", br=["BR-MSG-001"],
      pre=["Dealer is listed."], trig="Farmer taps Message on a listing.",
      main=["System opens or reuses the farmer–dealer conversation (UC-MSG-01).", "System posts a dealer card so the context is clear."],
      post=["Conversation open; counts toward review eligibility and dealer demand signals."]),
]
MODS.append(("M5 — Geospatial Dealer Discovery", "DLR", DLR, [F], [D],
             [(F, "UC-DLR-02"), (F, "UC-DLR-03"), (F, "UC-DLR-04"), (D, "UC-DLR-01"), (D, "UC-DLR-03"), (D, "UC-DLR-04")]))

# M6 -------------------------------------------------------------------------
MSG = [
 dict(id="UC-MSG-01", name="Start a conversation", actor=U, pri="M", fr="FR-MSG-001", br=["BR-MSG-001", "BR-MSG-006"],
      pre=["User logged in."], trig="User taps Message on a profile, listing, diagnosis or assistant fallback.",
      main=["System checks that the pair may message each other and neither has blocked the other.",
            "System returns the existing one-to-one conversation or creates one.", "Client opens the conversation."],
      exc=["1a. Not permitted or blocked: System refuses with a neutral message."], post=["Conversation exists with both participants."]),
 dict(id="UC-MSG-02", name="Send a message", actor=U, sec="media-service, speech-language-service", pri="M",
      fr="FR-MSG-003, 004, 006, 011", br=["BR-MSG-004", "BR-MSG-006"], pre=["User is a participant."], trig="User sends text, image, voice note or a card.",
      main=["Client assigns a client message ID and shows the message as Sending.", "Client sends it over the real-time connection (or HTTP fallback).",
            "System validates, stores it with the next sequence number in the conversation and acknowledges Sent.",
            "System publishes a message-sent event.", "Online recipients receive it in real time; offline recipients get a notification."],
      alt=["1a. Voice note: after storage, System transcribes it asynchronously and attaches the transcript.",
           "2a. Connection lost: client retries with the same client message ID; System returns the original acknowledgement."],
      exc=["3a. Attachment invalid: refused.", "3b. Sender blocked by recipient: refused."],
      post=["Message stored exactly once and ordered."]),
 dict(id="UC-MSG-03", name="Receive messages and receipts", actor=U, pri="M", fr="FR-MSG-004, 005, 007, 008, 015", br=["BR-MSG-005"],
      pre=["User is a participant."], trig="User comes online or opens a conversation.",
      main=["Client connects and sends the last sequence number seen per conversation.", "System delivers missed messages in order.",
            "Client acknowledges delivery; System records Delivered and informs the sender.",
            "When the conversation is open, client reports the highest read sequence; System records Read and informs the sender.",
            "Conversation list and badges update."],
      exc=["Receipt arrives for a lower state than recorded: ignored (states only move forward)."],
      post=["Receipt states and unread counts correct."]),
 dict(id="UC-MSG-04", name="Manage a group conversation", actor=E, sec=AD, pri="S", fr="FR-MSG-002", br=["BR-MSG-002"],
      pre=["Actor is an Expert or Administrator."], trig="Actor chooses New group.",
      main=["Actor names the group and adds participants.", "System checks the size limit and creates the group.",
            "Owner can add or remove participants later; removed users stop receiving new messages."],
      exc=["2a. Size limit exceeded: refused."], post=["Group exists with participants."]),
 dict(id="UC-MSG-05", name="Edit or delete a message", actor=U, pri="S", fr="FR-MSG-009", br=["BR-MSG-003"],
      pre=["User is the sender."], trig="User chooses Edit or Delete for everyone.",
      main=["System checks the time window.", "System stores the edit (marked Edited) or replaces content with a tombstone.",
            "System informs participants in real time."],
      exc=["1a. Window passed: refused."], post=["All participants see the same state."]),
 dict(id="UC-MSG-06", name="Block a user", actor=U, pri="M", fr="FR-MSG-010", br=["BR-MSG-006"],
      pre=["User logged in."], trig="User chooses Block on a profile or conversation.",
      main=["System records the block.", "Messages from the blocked user to the blocker are refused from then on."],
      alt=["Unblock: System removes the block."], post=["Block in force."]),
 dict(id="UC-MSG-07", name="View and manage notifications", actor=U, pri="M", fr="FR-MSG-013, 014, 015", br=["BR-MSG-007"],
      pre=["User logged in."], trig="User opens the notification centre or settings.",
      main=["System lists notifications newest first with type, text and link.", "User opens one; System marks it read and navigates to the target.",
            "User can mark all read, or turn types on or off in settings."],
      post=["Unread count updated; preferences stored."]),
]
MODS.append(("M6 — In-App Messaging and Notifications", "MSG", MSG, [F, E], [D, AD],
             [(F, "UC-MSG-01"), (F, "UC-MSG-02"), (F, "UC-MSG-03"), (F, "UC-MSG-05"), (F, "UC-MSG-06"), (F, "UC-MSG-07"),
              (E, "UC-MSG-04"), (D, "UC-MSG-02"), (D, "UC-MSG-03"), (AD, "UC-MSG-04")]))

# M7 -------------------------------------------------------------------------
VOX = [
 dict(id="UC-VOX-01", name="Transcribe speech", actor="Calling service (included use case)", pri="M", fr="FR-VOX-001, 002, 006, 008",
      br=["BR-VOX-001", "BR-VOX-002", "BR-VOX-003"], pre=["Audio uploaded."], trig="Included by UC-AST-02 and UC-MSG-02.",
      main=["System checks length and format and normalises to 16 kHz mono.", "System detects the language, or uses the preferred language when detection is uncertain.",
            "System transcribes and returns text with confidence."],
      exc=["1a. Too long or unsupported format: refused.", "3a. Model unavailable: error returned so the caller falls back to text."],
      post=["Transcript and confidence returned."]),
 dict(id="UC-VOX-02", name="Translate text", actor="Calling service (included use case)", pri="M", fr="FR-VOX-003, FR-VOX-005",
      br=[], pre=["Text and target language known."], trig="Included by UC-COM-08, UC-MSG-02 and the assistant pipeline.",
      main=["System applies the agricultural glossary.", "System translates directly to or from English, or pivots through English for Indic-to-Indic.",
            "System returns the translation."],
      exc=["2a. Model unavailable: original text returned with an unavailable flag."], post=["Translation returned (and cached by the caller)."]),
 dict(id="UC-VOX-03", name="Listen to text", actor=U, sec="speech-language-service", pri="M", fr="FR-VOX-004, FR-VOX-007", br=[],
      pre=["Text available in a supported language."], trig="User taps Listen, or UC-AST-02 completes.",
      main=["System synthesises speech for the text in its language.", "Client plays the audio; it is cached for repeat plays."],
      exc=["1a. Synthesis fails: Listen button disabled with notice; text remains."], post=["Audio played."]),
]
MODS.append(("M7 — Multilingual Voice", "VOX", VOX, [F], ["Calling\nservice"],
             [(F, "UC-VOX-03"), ("Calling\nservice", "UC-VOX-01"), ("Calling\nservice", "UC-VOX-02")]))

ALL = [u for m in MODS for u in m[2]]

# ---------------------------------------------------------------- story
story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: actors, {len(MODS)} use case diagrams and {len(ALL)} use case specifications for M0–M7"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Consistency pass with AGN-DOC-04: UC-COM-01 covers FR-COM-010 and BR-COM-003; BR-MSG-008 cited in UC-DIS-03 and UC-AST-01; BR-PLT-001 cited in UC-AST-01; open questions OQ-UC-01 and 02 resolved in AGN-DOC-04"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document describes how each actor uses AgroNova to reach a goal, step by step, including what happens "
            "when things go wrong. It turns the functional requirements of AGN-DOC-02 into observable behaviour that "
            "designers can build against and testers can verify. Business rules are referenced by ID; their exact values "
            "live in AGN-DOC-04."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-01 Project Blueprint (v1.1)", "Actors, modules, terminology"],
             ["AGN-DOC-02 Product Requirements Document", "Every use case lists the FRs it realises"],
             ["AGN-DOC-04 Business Rules Catalogue", "Defines every BR referenced here"],
             ["AGN-DOC-07 Sequence and State Diagrams", "Shows how services carry out these flows"],
             ["AGN-DOC-23 QA Test Scenarios", "Main, alternate and exception flows become test cases"]],
            [0.38, 0.62]),
          H2("1.4 Conventions"),
          T(["Element", "Convention"],
            [["Use case ID", "UC-&lt;MOD&gt;-nn, numbered within module"],
             ["Main flow", "Numbered steps written as actor or System actions"],
             ["Alternate flow", "Labelled with the step it branches from, e.g. 3a; ends in success"],
             ["Exception flow", "Labelled the same way; ends without the goal being reached, or with a degraded result"],
             ["System", "The platform as a whole; services are named only where the split matters to the actor"],
             ["«include»", "Behaviour always performed as part of another use case (e.g. UC-VOX-01 in UC-AST-02)"],
             ["«extend»", "Optional behaviour added under a condition (e.g. Ask an expert from an assistant fallback)"]],
            [0.22, 0.78]),
          PageBreak()]

# Actors
story += [H1("2. Actors"),
          T(["Actor", "Type", "Description", "Goals"],
            [["Visitor", "Primary, human", "Person not yet logged in", "Register, recover access"],
             ["Farmer", "Primary, human", "Registered user with the Farmer role", "Get advice, diagnose crops, decide when and where to sell, talk to experts and dealers"],
             ["Agricultural Expert", "Primary, human", "Verified advisor", "Help farmers, verify answers and diagnoses"],
             ["Dealer", "Primary, human", "Verified input seller", "Be found, answer farmers"],
             ["Moderator", "Primary, human", "Community safety role", "Keep content safe and on-topic"],
             ["Administrator", "Primary, human", "Platform operator", "Verify users, manage corpus, data and models"],
             ["System (scheduler)", "Primary, time", "Scheduled jobs inside the platform", "Ingest data, train and publish forecasts"],
             ["AGMARKNET API", "Secondary, external system", "Public market data source", "Supply prices and arrivals"],
             ["Calling service", "Secondary, internal", "A platform service that includes a voice use case", "Obtain transcripts, translations"]],
            [0.17, 0.17, 0.3, 0.36], bold_first=True),
          H2("2.1 Actor–module matrix"),
          T(["Actor", "M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7"],
            [["Visitor", "●", "", "", "", "", "", "", ""],
             ["Farmer", "●", "●", "●", "●", "●", "●", "●", "●"],
             ["Agricultural Expert", "●", "●", "●", "○", "●", "○", "●", "●"],
             ["Dealer", "●", "○", "", "○", "○", "●", "●", "○"],
             ["Moderator", "○", "", "", "", "●", "○", "○", ""],
             ["Administrator", "●", "●", "●", "●", "○", "●", "●", ""],
             ["System (scheduler)", "", "", "", "●", "", "", "", ""]],
            [0.28] + [0.09]*8, bold_first=True),
          P("● primary participation · ○ inherits Farmer-level capabilities or participates indirectly", "small"),
          H2("2.2 Use case summary"),
          T(["ID", "Use case", "Primary actor", "Pri."], [[u["id"], u["name"], u["actor"], u["pri"]] for u in ALL],
            [0.15, 0.5, 0.27, 0.08]),
          PageBreak()]

# Modules
for i, (title, code, ucs, left, right, links) in enumerate(MODS):
    sec = i + 3
    story += [H1(f"{sec}. {title}"),
              Fig(uc_diagram(f"AgroNova — {title.split(' — ')[1]}", [(u["id"], u["name"]) for u in ucs], left, right, links),
                  f"Figure {sec}.1 — Use case diagram, {code}"),
              SP(6)]
    for u in ucs:
        story += spec(u)
    story += [PageBreak()]

# Relationships and traceability
nsec = len(MODS) + 3
story += [H1(f"{nsec}. Relationships Between Use Cases"),
          T(["From", "Relationship", "To", "Condition"],
            [["UC-AST-02", "«include»", "UC-VOX-01", "Always"],
             ["UC-AST-02", "«include»", "UC-VOX-03", "Always (text shown if it fails)"],
             ["UC-AST-01", "«extend» by", "UC-MSG-01", "Relevance below threshold; user accepts Ask an expert"],
             ["UC-DIS-01", "«extend» by", "UC-DIS-03", "Result Unsure, or user chooses Ask an expert"],
             ["UC-DIS-03", "«include»", "UC-MSG-02", "Always"],
             ["UC-DLR-04", "«include»", "UC-MSG-01", "Always"],
             ["UC-COM-08", "«include»", "UC-VOX-02", "Always"],
             ["UC-MSG-02", "«include»", "UC-VOX-01", "Voice note messages"],
             ["UC-MKT-01", "triggers (event)", "UC-MKT-06, UC-MKT-07", "New data ingested; drift detected"],
             ["UC-DIS-05", "uses", "UC-AST-05 pattern", "Model and corpus changes both versioned and audited"]],
            [0.15, 0.17, 0.25, 0.43]),
          H1(f"{nsec + 1}. Requirement Coverage"),
          P("Every Must and Should functional requirement in AGN-DOC-02 is realised by at least one use case. "
            "Platform-internal requirements without a user-visible flow are covered by design documents instead."),
          T(["Requirement range", "Use cases"],
            [["FR-IDN-001 to 010", "UC-IDN-01 to 08"],
             ["FR-AST-001 to 012", "UC-AST-01 to 06"],
             ["FR-DIS-001 to 011", "UC-DIS-01 to 05"],
             ["FR-MKT-001 to 016", "UC-MKT-01 to 08"],
             ["FR-COM-001 to 011", "UC-COM-01 to 08"],
             ["FR-DLR-001 to 009", "UC-DLR-01 to 04, UC-IDN-04, 05, UC-COM-06"],
             ["FR-MSG-001 to 015", "UC-MSG-01 to 07, UC-COM-06, UC-DIS-03"],
             ["FR-VOX-001 to 008", "UC-VOX-01 to 03, UC-AST-02"]],
            [0.35, 0.65]),
          H1(f"{nsec + 2}. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-UC-01", "Whether Dealers may start conversations with Farmers they have never talked to (spam risk)", "AGN-DOC-04 (BR-MSG-001)"],
             ["OQ-UC-02", "Whether Experts can be suggested automatically by crop and district, or only by explicit choice", "AGN-DOC-04"],
             ["OQ-UC-03", "Whether assistant sessions are visible to experts when a farmer escalates", "AGN-DOC-20 (privacy)"]],
            [0.13, 0.62, 0.25])]

build(doc, story)
print("ok", len(ALL))
