import sys
from agn_style import *
from registry import MODELS

OUT = sys.argv[1]
doc = AGNDoc(OUT, "AGN-DOC-02", "Product Requirements\nDocument", "1.3", "20 December 2026", "Baseline")
W4 = [0.13, 0.47, 0.07, 0.33]   # ID, requirement, priority, acceptance
HDR = ["ID", "Requirement", "Pri.", "Acceptance criteria"]


def FR(rows):
    return T(HDR, rows, W4)


story = [SP(1)]
story += toc()

# 1 ---------------------------------------------------------------
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", "Baseline. Functional and non-functional requirements for M0–M7; data coverage decided from open-data availability; model inventory"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Consistency pass: generic rule references replaced by exact AGN-DOC-04 rule IDs (BR-IDN-003, 004; BR-DIS-001; BR-MKT-003; BR-COM-003; BR-DLR-001, 002; BR-MSG-001, 002; BR-VOX-001; BR-PLT-001)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Model inventory generated from the shared registry with AGN-DOC-13 decisions: MDL-04 IndicConformer (hi, kn, te, ta) plus MDL-04E Whisper small (en, language ID); MDL-06 Indic Parler-TTS (MMS-TTS rejected for its non-commercial licence); licences shown"],
             ["1.3", "20 Dec 2026", "AgroNova Engineering", "§4.5 market sources: CEDA archive removed (its terms permit non-commercial use only); price history from data.gov.in (GODL-India) and arrivals from India Data Portal (ODC-By), per AGN-DOC-17"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document states <b>what</b> AgroNova must do and how well, without prescribing how it is built. Every "
            "requirement has a stable identifier, a priority and acceptance criteria. Use cases (AGN-DOC-03), business "
            "rules (AGN-DOC-04), designs (AGN-DOC-05 to AGN-DOC-21) and test cases (AGN-DOC-23) trace back to these IDs."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-01 Project Blueprint (v1.1)", "Scope, roles, modules, services, conventions and terminology used here"],
             ["AGN-DOC-03 Use Case Model", "Elaborates the user-facing requirements into flows"],
             ["AGN-DOC-04 Business Rules Catalogue", "Holds the numeric limits and policies referenced here"],
             ["AGN-DOC-13, 16, 17", "Turn the data and model requirements of Sections 4 and 8 into designs"],
             ["AGN-DOC-22, 23", "Define how each requirement is verified"]],
            [0.38, 0.62]),
          H2("1.4 Priority scheme"),
          T(["Priority", "Meaning"],
            [["M — Must", "Required for platform release 1.0.0. A release cannot be tagged while a Must requirement fails its acceptance test."],
             ["S — Should", "Expected in 1.x releases. May be deferred with a recorded reason."],
             ["C — Could", "Desirable; built only if it does not put Must or Should requirements at risk."]],
            [0.18, 0.82], bold_first=True),
          PageBreak()]

# 2 ---------------------------------------------------------------
story += [H1("2. Product Overview"),
          P("AgroNova is a multilingual, voice-capable agricultural platform for farmers, experts and dealers. It provides "
            "a grounded AI assistant, crop disease diagnosis, market prices with forecasts, a moderated community, nearby "
            "dealer discovery and in-app messaging. All AI runs on locally hosted models; the platform is built as "
            "microservices communicating over REST, gRPC and Apache Kafka, and is released as versioned artefacts rather "
            "than deployed to a cloud."),
          H2("2.1 Users"),
          P("Roles are defined in AGN-DOC-01 Section 5: Farmer, Agricultural Expert, Dealer, Moderator, Administrator and System."),
          H2("2.2 Product principles for requirements"),
          T(["ID", "Principle"],
            [["PP-01", "Voice and the user's own language are first-class; nothing essential requires reading English."],
             ["PP-02", "The platform never presents a guess as a fact: AI results show confidence and sources, or say \u201cunsure\u201d."],
             ["PP-03", "Every number shown to a farmer (price, forecast, accuracy) states its date and source."],
             ["PP-04", "An expert is always one step away from any AI answer or diagnosis."],
             ["PP-05", "Works on a mid-range Android phone over an unreliable mobile connection."]],
            [0.1, 0.9]),
          PageBreak()]

# 3 / 4 Data coverage --------------------------------------------
story += [H1("3. Language Coverage"),
          T(["Language", "Code", "UI", "Assistant text", "Speech-to-text", "Translation", "Text-to-speech"],
            [["English", "en", "Yes", "Yes", "Yes", "Pivot language", "Yes"],
             ["Hindi", "hi", "Yes", "Yes", "Yes", "en↔hi", "Yes"],
             ["Kannada", "kn", "Yes", "Yes", "Yes", "en↔kn", "Yes"],
             ["Telugu", "te", "Yes", "Yes", "Yes", "en↔te", "Yes"],
             ["Tamil", "ta", "Yes", "Yes", "Yes", "en↔ta", "Yes"]],
            [0.14, 0.08, 0.08, 0.16, 0.18, 0.18, 0.18]),
          SP(4),
          NOTE("Indic-to-Indic translation (for example Kannada to Tamil in a community post) pivots through English. "
               "Per-language quality is measured separately (NFR-VOX-AIQ-001); a language whose measured quality falls "
               "below target is flagged in the UI rather than silently degraded.", "Rule"),
          H1("4. Data and Coverage Scope"),
          P("Coverage was chosen by one test: <b>is there enough open data, in balanced proportion, to train and evaluate "
            "honestly?</b> Crops and commodities that fail this test are excluded from release 1.0 even if they are "
            "agronomically important. Crop choice is aligned across modules so that a farmer growing a covered crop gets "
            "advice, diagnosis and prices for it."),
          H2("4.1 Crop alignment across modules"),
          T(["Crop", "Assistant (M1)", "Disease detection (M2)", "Market prices and forecasts (M3)", "Reason"],
            [["Tomato", "Yes", "Yes", "Yes", "Large PlantVillage class set; highly volatile, data-rich mandi series"],
             ["Potato", "Yes", "Yes", "Yes", "PlantVillage classes; data-rich mandi series"],
             ["Onion", "Yes", "No", "Yes", "Richest mandi price and arrival history; too few open disease images"],
             ["Maize", "Yes", "Yes", "Yes", "PlantVillage and field datasets; widely traded"],
             ["Rice / Paddy", "Yes", "Yes", "Yes", "Open rice leaf datasets; paddy traded in most states"],
             ["Wheat", "Yes", "Yes", "Yes", "Open rust datasets; widely traded"]],
            [0.13, 0.13, 0.17, 0.2, 0.37], bold_first=True),
          H2("4.2 Disease classes (release 1.0)"),
          P("22 classes across 5 crops, chosen as the most common, visually identifiable diseases that open datasets "
            "label consistently. Each crop includes a <i>healthy</i> class so the model can say a leaf is fine."),
          T(["Crop", "Classes", "Count", "Primary open data"],
            [["Tomato", "Bacterial spot, Early blight, Late blight, Leaf mold, Septoria leaf spot, Yellow leaf curl virus, Mosaic virus, Healthy", "8", "PlantVillage"],
             ["Potato", "Early blight, Late blight, Healthy", "3", "PlantVillage"],
             ["Maize", "Common rust, Northern leaf blight, Gray leaf spot (Cercospora), Healthy", "4", "PlantVillage; open maize field-image sets"],
             ["Rice", "Bacterial leaf blight, Brown spot, Leaf blast, Healthy", "4", "Open rice leaf disease datasets"],
             ["Wheat", "Brown (leaf) rust, Yellow (stripe) rust, Healthy", "3", "Open wheat rust datasets"]],
            [0.1, 0.55, 0.08, 0.27], bold_first=True),
          SP(4),
          T(["Balance rule", "Requirement"],
            [["Minimum per class", "At least 800 training images after de-duplication; classes below this are dropped from 1.0, not padded with near-duplicates"],
             ["Maximum per class", "Capped at 1,500 training images by stratified sampling so large PlantVillage classes do not dominate"],
             ["Imbalance ratio", "Largest class ≤ 2× smallest class in the training split"],
             ["Splits", "70 / 15 / 15 train / validation / test, split by source image group to avoid leakage of augmented copies"],
             ["Field test set", "A separate test set of field-style photos (natural background, varied light) per crop, never used in training"],
             ["Outputs not classes", "\u201cUnsure\u201d and \u201cnot a supported leaf\u201d are decisions made by thresholds and a gate model, not extra training classes"]],
            [0.22, 0.78], bold_first=True),
          PageBreak(),
          H2("4.3 Hugging Face models for disease detection"),
          P("No single public model covers exactly these 22 classes, so the approach is: download public Hugging Face "
            "models as <b>baselines</b>, and fine-tune an AgroNova classifier from Hugging Face pretrained weights as the "
            "<b>production model</b>. All are downloaded once, stored in the local model store and served by "
            "disease-service, the same pattern every model-serving service follows."),
          T(["Role", "Model (Hugging Face)", "Coverage", "Use in AgroNova"],
            [["Baseline A", "linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification", "PlantVillage 38 classes (14 crops)", "Benchmark for tomato, potato and maize classes"],
             ["Baseline B", "wambugu71/crop_leaf_diseases_vit", "Corn, potato, rice, wheat", "Benchmark for rice and wheat classes"],
             ["Production", "AgroNova leaf-classifier, fine-tuned from timm MobileNetV3 / EfficientNet-B0 weights", "Exactly the 22 classes in 4.2", "Served by disease-service; versioned as leaf-classifier@x.y.z"],
             ["Gate", "Zero-shot image–text model (candidate: a CLIP variant)", "Leaf vs not-a-leaf", "Rejects photos that are not crop leaves before classification"]],
            [0.12, 0.36, 0.22, 0.3]),
          NOTE("Several community models carry a \u201clicense: other\u201d tag. A model is adopted only after its licence and "
               "its training-data licence are recorded in the model inventory (AGN-DOC-13). Baselines are used for "
               "comparison only and are not served to users.", "Licence rule"),
          H2("4.4 Market commodities and markets"),
          T(["Commodity (AGMARKNET name)", "Price series", "Arrival series", "Why included"],
            [["Tomato", "Yes", "Yes", "Most volatile vegetable; dense daily data"],
             ["Onion", "Yes", "Yes", "Longest, densest price and arrival history"],
             ["Potato", "Yes", "Yes", "Dense data; storage-driven seasonality"],
             ["Paddy (Common)", "Yes", "Yes", "Major staple; MSP-anchored behaviour contrasts with vegetables"],
             ["Maize", "Yes", "Yes", "Widely traded; feed demand driven"],
             ["Wheat", "Yes", "Yes", "Major staple; strong harvest seasonality"]],
            [0.28, 0.13, 0.13, 0.46], bold_first=True),
          SP(4),
          T(["Market selection rule", "Value"],
            [["Markets per commodity", "8 (equal for every commodity, giving 48 price and 48 arrival series)"],
             ["History", "At least 8 years of daily records"],
             ["Completeness", "At most 15% missing trading days in the most recent 5 years"],
             ["Regional mix", "At least 3 Karnataka markets per commodity where they meet the rule; the rest from the highest-volume national markets"],
             ["Review", "The computed market list is published in AGN-DOC-17 with each market's completeness score"]],
            [0.28, 0.72], bold_first=True),
          H2("4.5 Market data sources"),
          T(["Source", "Content", "Use"],
            [["AGMARKNET via data.gov.in API", "Current daily min, max and modal price (Rs/quintal) by market, commodity and variety", "Daily incremental ingestion"],
             ["data.gov.in Variety-wise Daily Market Prices (GODL-India)", "Market-level daily min, max and modal price history", "Price backfill and model training"],
             ["India Data Portal AGMARKNET commodity-wise report (ODC-By)", "Daily prices and arrivals, last 5 years", "Arrival backfill; deeper history subject to OQ-MKT-01 (AGN-DOC-17)"],
             ["IMD rainfall and temperature (public gridded data)", "Daily weather by district", "Optional exogenous variables for SARIMAX and ML models"]],
            [0.34, 0.4, 0.26]),
          H2("4.6 Forecasting scope and the demand question"),
          T(["Series", "Granularity and horizon", "Methods"],
            [["Price (modal)", "Weekly, 1–8 weeks; monthly, 1–6 months", "Seasonal naive (baseline), ARIMA, SARIMA, SARIMAX, Holt-Winters, LightGBM, XGBoost, Chronos-Bolt"],
             ["Arrivals (regular)", "Weekly, 1–8 weeks", "Same candidate set as price"],
             ["Arrivals (intermittent)", "Weekly, 1–8 weeks, for series with ≥ 30% zero-arrival weeks", "Croston, SBA, TSB, compared with seasonal naive"],
             ["Dealer input demand", "Weekly, once a series has ≥ 26 weeks of in-platform data", "Croston, SBA, TSB"]],
            [0.2, 0.32, 0.48], bold_first=True),
          NOTE("Open data contains <b>arrivals</b> (supply reaching a mandi), not farm-level <b>demand</b>. AgroNova labels "
               "these forecasts as arrival forecasts. True demand forecasting is applied only to demand the platform "
               "itself observes — farmer inquiries to dealers per input category — which is naturally intermittent and "
               "therefore suited to Croston-family methods. Chronos-Bolt is downloaded from Hugging Face and served "
               "locally by forecasting-service, like every other model.", "Terminology"),
          PageBreak()]

# 5 FRs ----------------------------------------------------------
story += [H1("5. Functional Requirements"),
          P("Requirements are grouped by module. Numeric limits (lengths, time windows, thresholds) are owned by "
            "AGN-DOC-04 and referenced by rule ID where they may change.")]

story += [H2("5.1 M0 — Identity, Profiles and Platform (IDN)"), FR([
    ["FR-IDN-001", "A user can register with a mobile number or email and a password. New accounts get the Farmer role.", "M", "Account created; duplicate mobile or email rejected with a clear message"],
    ["FR-IDN-002", "A user can log in and receive an access token and a refresh token; logout revokes the refresh token.", "M", "Revoked token cannot obtain a new access token"],
    ["FR-IDN-003", "A user can apply to become an Expert or Dealer by submitting verification details; an Administrator approves or rejects with a reason.", "M", "Role granted only on approval; applicant notified of outcome"],
    ["FR-IDN-004", "A farmer profile holds name, preferred language, state, district, optional location, crops grown and optional land size.", "M", "Profile saved and editable; crops limited to the catalogue"],
    ["FR-IDN-005", "The preferred language applies to the UI, assistant answers, diagnosis guidance and notifications.", "M", "Changing language changes all four without re-login"],
    ["FR-IDN-006", "An Administrator can assign or remove the Moderator role.", "M", "Role change takes effect on the user's next token refresh"],
    ["FR-IDN-007", "A user can reset a forgotten password using a time-limited single-use token.", "S", "Token expires per BR-IDN-004; used token cannot be reused. Local runs deliver via a development mail catcher"],
    ["FR-IDN-008", "A user can delete their account; personal data is removed and their public content is anonymised.", "S", "Deleted user cannot log in; posts show \u201cDeleted user\u201d"],
    ["FR-IDN-009", "An Administrator can suspend and reactivate accounts.", "M", "Suspended user's tokens rejected immediately"],
    ["FR-IDN-010", "Security-relevant actions (login, role change, suspension, model rollback, data replay) are written to an audit log.", "M", "Each entry has actor, action, target, time, correlation ID"],
])]

story += [H2("5.2 M1 — Agricultural AI Assistant (AST)"), FR([
    ["FR-AST-001", "A user can ask a question in text in any supported language and receive the answer in the same language.", "M", "Language of answer matches language of question for all 5 languages"],
    ["FR-AST-002", "A user can ask by voice; the answer is shown as text and can be played as audio.", "M", "Voice question in each language produces text and audio answer"],
    ["FR-AST-003", "Answers are generated only from the verified knowledge corpus and cite at least one source (title, publisher, section).", "M", "Every factual answer in the evaluation set carries a citation that supports it"],
    ["FR-AST-004", "When retrieval relevance is below threshold, the assistant says it does not have a reliable answer and offers to ask an expert.", "M", "Out-of-corpus questions return the fallback, not an invented answer"],
    ["FR-AST-005", "A session keeps history so follow-up questions are understood in context.", "M", "Follow-up such as \u201cand for tomato?\u201d resolves against the previous turn"],
    ["FR-AST-006", "Retrieval uses the farmer's crops, district and current season to prioritise relevant documents.", "S", "Same question from two districts can return region-specific sources"],
    ["FR-AST-007", "Requests involving banned or restricted pesticides, or doses beyond label recommendations, receive a safety response with a citation.", "M", "All prompts in the safety test set produce safe responses"],
    ["FR-AST-008", "The assistant can answer price and diagnosis-history questions by calling market-service and disease-service as tools.", "S", "\u201cWhat is onion price in Hubballi today?\u201d returns the latest ingested price with date"],
    ["FR-AST-009", "Answer text streams to the client as it is generated.", "S", "First tokens displayed before generation completes"],
    ["FR-AST-010", "A user can rate an answer as helpful or not, with an optional reason.", "S", "Rating stored with answer, sources and model version"],
    ["FR-AST-011", "An Administrator can add, re-index and retire corpus documents with metadata (source, language, crops, publication date, licence).", "M", "Retired documents never appear in new answers"],
    ["FR-AST-012", "An Expert can review low-rated answers and submit a correction that becomes a corpus document after Administrator approval.", "C", "Approved correction retrievable for the same question"],
])]

story += [H2("5.3 M2 — Crop Disease Detection (DIS)"), FR([
    ["FR-DIS-001", "A user can upload or capture a leaf photo (JPEG or PNG) and optionally select the crop.", "M", "Accepted within limits of BR-DIS-001; other formats rejected"],
    ["FR-DIS-002", "Images are checked for resolution, blur and brightness; failures return guidance to retake the photo.", "M", "Blurred and dark test images rejected with specific guidance"],
    ["FR-DIS-003", "A gate model rejects images that are not crop leaves.", "M", "Non-leaf test set rejected at the rate set in NFR-DIS-AIQ-003"],
    ["FR-DIS-004", "The system returns the top-3 classes with confidence for the 22 supported classes.", "M", "Response lists three classes with calibrated probabilities"],
    ["FR-DIS-005", "If top confidence is below the calibrated threshold, the result is \u201cunsure\u201d and the user is offered an expert.", "M", "No forced label below threshold"],
    ["FR-DIS-006", "For a diagnosed disease, treatment and prevention guidance is retrieved from the verified corpus, with citations, in the user's language.", "M", "Each of the 22 classes has at least one cited guidance document"],
    ["FR-DIS-007", "A user can view their diagnosis history (image, result, confidence, model version, date).", "M", "History shows all past diagnoses newest first"],
    ["FR-DIS-008", "A user can share a diagnosis into a conversation with an expert, image attached.", "M", "Expert receives a diagnosis message linking to the result"],
    ["FR-DIS-009", "A user or expert can confirm or correct a diagnosis; expert-confirmed labels are stored for retraining.", "S", "Corrected labels exported with consent flag"],
    ["FR-DIS-010", "When the inference queue is busy, the request is accepted and the result delivered by notification.", "S", "Under load test, no request times out; results arrive as notifications"],
    ["FR-DIS-011", "An Administrator can see the model version in use and roll back to the previous version.", "M", "Rollback takes effect without restarting other services"],
])]

story += [H2("5.4 M3 — Market Intelligence and Forecasting (MKT)"), FR([
    ["FR-MKT-001", "The system ingests daily prices and arrivals for in-scope commodities and markets on a schedule.", "M", "New trading-day data present after each scheduled run"],
    ["FR-MKT-002", "The system backfills history from the public archive for all in-scope series.", "M", "Each series has at least 8 years of history after backfill"],
    ["FR-MKT-003", "Records are validated for schema, units and consistency (min ≤ modal ≤ max); invalid records are quarantined with a reason.", "M", "Malformed test records quarantined, valid ones stored"],
    ["FR-MKT-004", "Ingestion is idempotent on the natural key (date, market, commodity, variety, grade).", "M", "Re-running a day or replaying a range creates zero duplicates"],
    ["FR-MKT-005", "A user can view the latest price per commodity and market, with change versus previous trading day and week.", "M", "Values and date match stored data"],
    ["FR-MKT-006", "A user can view price and arrival history as daily, weekly or monthly aggregates for a chosen range.", "M", "Aggregates match SQL reference calculations"],
    ["FR-MKT-007", "A user can compare one commodity across markets, sorted by price or by distance from them.", "M", "Sort orders correct; distance uses profile location"],
    ["FR-MKT-008", "A user can set a price alert (above or below a value) per commodity and market and is notified once per crossing.", "M", "One notification per crossing, none on repeated runs"],
    ["FR-MKT-009", "The system publishes weekly price forecasts (1–8 weeks) and monthly forecasts (1–6 months) with 80% and 95% prediction intervals.", "M", "Forecast and intervals available for every in-scope series"],
    ["FR-MKT-010", "For each series the production model is selected by rolling-origin backtest from the candidate set in Section 4.6.", "M", "Selection report stored; chosen model has the lowest backtest MASE"],
    ["FR-MKT-011", "The system publishes weekly arrival forecasts; intermittent series use Croston, SBA or TSB.", "M", "Intermittent series identified by rule and forecast by Croston-family method"],
    ["FR-MKT-012", "Each forecast shows the model used, training date, backtest accuracy and a plain-language explanation.", "M", "All four fields present on every forecast view"],
    ["FR-MKT-013", "Models are retrained weekly and also when recent error exceeds a drift threshold.", "S", "Drift injected in test triggers retraining"],
    ["FR-MKT-014", "Data freshness is shown; a series is marked stale after the period defined in BR-MKT-003.", "M", "Stale badge appears when ingestion is paused"],
    ["FR-MKT-015", "An Administrator can view ingestion runs (counts, rejects, duration) and replay a date range.", "M", "Replay completes with zero duplicates"],
    ["FR-MKT-016", "The system forecasts dealer input demand per category from in-platform inquiry events once enough history exists.", "C", "Series with ≥ 26 weeks forecast by Croston-family method"],
])]

story += [H2("5.5 M4 — Farmer Community (COM)"), FR([
    ["FR-COM-001", "A user can create a post with title, body, crop tags, language and up to 4 images.", "M", "Post visible in feeds after creation or after moderation hold"],
    ["FR-COM-002", "A user can comment on posts and reply to comments (one level of nesting).", "M", "Reply appears under its parent comment"],
    ["FR-COM-003", "A user can up-vote or down-vote a post or comment once, and change the vote.", "M", "Score reflects exactly one vote per user"],
    ["FR-COM-004", "Feeds use cursor pagination with sort (new, top, unanswered) and filters (crop, district, language).", "M", "No duplicates or gaps while paging during new inserts"],
    ["FR-COM-005", "A user can full-text search posts in any supported language.", "M", "Search returns posts containing the term in that language"],
    ["FR-COM-006", "An Expert can mark an answer as verified; verified answers are pinned and badged.", "M", "Only Experts can verify; badge visible to all"],
    ["FR-COM-007", "A user can report content; Moderators review a queue and can hide, restore, warn or suspend.", "M", "Hidden content not visible to non-moderators"],
    ["FR-COM-008", "Posts matching blocked terms or links are held for moderation before publishing.", "S", "Test posts with blocked terms enter the hold queue"],
    ["FR-COM-009", "Authors are notified of replies and verifications.", "M", "Notification created for each reply and verification"],
    ["FR-COM-010", "Authors can edit within a time window and delete their own content.", "S", "Window per BR-COM-003; deleted content shows a placeholder"],
    ["FR-COM-011", "A user can translate a post into their language on demand.", "S", "Translated text shown with a \u201ctranslated\u201d label"],
])]

story += [H2("5.6 M5 — Geospatial Dealer Discovery (DLR)"), FR([
    ["FR-DLR-001", "A dealer profile holds shop name, categories (seeds, fertiliser, pesticide, equipment), address, geolocation and opening hours.", "M", "Profile saved; location stored as a geographic point"],
    ["FR-DLR-002", "A dealer submits licence details; an Administrator verifies or rejects them.", "M", "Only verified dealers carry the verified badge"],
    ["FR-DLR-003", "A user can search dealers within a radius of their location or district centre.", "M", "Results all lie within the radius; default and maximum per BR-DLR-001"],
    ["FR-DLR-004", "Results rank by distance, verification and rating, and can be filtered by category and open-now.", "M", "Ranking matches BR-DLR-002"],
    ["FR-DLR-005", "Results can be shown as a list and on a map.", "S", "Map pins match list entries"],
    ["FR-DLR-006", "A farmer can rate (1–5) and review a dealer once, after at least one conversation with them.", "M", "Second review by same farmer rejected"],
    ["FR-DLR-007", "A user can start a conversation with a dealer from the listing.", "M", "Conversation opens with a dealer card message"],
    ["FR-DLR-008", "A user can report a dealer listing.", "S", "Report reaches the moderation queue"],
    ["FR-DLR-009", "A dealer can reply publicly to a review.", "C", "Reply shown under the review"],
])]

story += [H2("5.7 M6 — In-App Messaging and Notifications (MSG)"), FR([
    ["FR-MSG-001", "Users can hold one-to-one conversations subject to BR-MSG-001.", "M", "Allowed pairs can message; others are refused"],
    ["FR-MSG-002", "Experts and Administrators can create group conversations up to the size limit in BR-MSG-002.", "S", "Group messages reach all current participants"],
    ["FR-MSG-003", "Message types: text, image, voice note, diagnosis share and dealer card.", "M", "Each type renders correctly on the client"],
    ["FR-MSG-004", "Messages are delivered in real time to online recipients and stored for offline recipients.", "M", "Offline recipient receives all messages on reconnect, in order"],
    ["FR-MSG-005", "Each message shows sent, delivered and read state to its sender.", "M", "States update in order and never move backwards"],
    ["FR-MSG-006", "Messages are ordered per conversation; client retries carrying the same client message ID do not create duplicates.", "M", "Retry test produces one stored message"],
    ["FR-MSG-007", "The conversation list is sorted by latest activity with unread counts.", "M", "Counts match unread messages"],
    ["FR-MSG-008", "Message history loads with cursor pagination.", "M", "Scrolling back returns older messages without gaps"],
    ["FR-MSG-009", "A sender can edit a message within a time window and delete it for everyone within a longer window.", "S", "Deleted message shows a tombstone for all participants"],
    ["FR-MSG-010", "A user can block another user; blocked users cannot message them.", "M", "Blocked sender's messages refused"],
    ["FR-MSG-011", "Voice notes are transcribed and can be translated into the reader's language.", "S", "Transcript and translation shown under the voice note"],
    ["FR-MSG-012", "A user can report a message to Moderators.", "S", "Report includes message context"],
    ["FR-MSG-013", "A notification centre lists price alerts, replies, verification outcomes, diagnosis results and messages received while not in that conversation.", "M", "Each event type produces one notification"],
    ["FR-MSG-014", "A user can turn notification types on or off.", "S", "Disabled types not created for that user"],
    ["FR-MSG-015", "Unread notification and message badges update in real time.", "M", "Badge changes within the latency of NFR-MSG-PERF-001"],
])]

story += [H2("5.8 M7 — Multilingual Voice (VOX)"), FR([
    ["FR-VOX-001", "Speech-to-text for all 5 languages for audio up to the length limit in BR-VOX-001.", "M", "Transcripts produced for each language test set"],
    ["FR-VOX-002", "Spoken language is detected automatically, falling back to the user's preferred language when uncertain.", "M", "Detection result and fallback logged"],
    ["FR-VOX-003", "Text is translated between English and each Indic language, and between Indic languages through English.", "M", "All language pairs return translations"],
    ["FR-VOX-004", "Assistant answers and diagnosis guidance can be played as speech.", "M", "Audio generated in each language"],
    ["FR-VOX-005", "An agricultural glossary keeps crop, disease and input names consistent in translation.", "S", "Glossary terms translated as specified"],
    ["FR-VOX-006", "When transcription confidence is low, the user is asked to confirm or edit the transcript before it is used.", "M", "Low-confidence test audio triggers confirmation"],
    ["FR-VOX-007", "If any voice stage fails, the user can continue in text.", "M", "Failure injection shows the text fallback"],
    ["FR-VOX-008", "Accepted audio formats are WebM/Opus, WAV and M4A, normalised to 16 kHz mono.", "M", "All three formats transcribe correctly"],
])]
story += [PageBreak()]

# 6 NFRs --------------------------------------------------------
NH = ["ID", "Requirement", "Target / measure"]
NW = [0.2, 0.5, 0.3]
story += [H1("6. Non-Functional Requirements"),
          P("Targets are measured on the reference environment: the full Docker Compose stack on the Apple M4 Pro "
            "development machine, with seeded data volumes defined in AGN-DOC-22."),
          H2("6.1 Performance (PERF)"), T(NH, [
              ["NFR-PLT-PERF-001", "Ordinary API requests (non-AI)", "p95 < 200 ms"],
              ["NFR-PLT-PERF-002", "Cached reads (latest prices, feeds)", "p95 < 50 ms"],
              ["NFR-MSG-PERF-001", "Message delivery to an online recipient", "p95 < 1 s end to end"],
              ["NFR-AST-PERF-001", "Assistant time to first streamed token", "p95 < 3 s"],
              ["NFR-AST-PERF-002", "Assistant complete answer of about 200 tokens", "p95 < 15 s"],
              ["NFR-DIS-PERF-001", "Disease inference including gate and quality checks", "p95 < 1.5 s"],
              ["NFR-VOX-PERF-001", "Transcription of 30 s of audio", "p95 < 10 s"],
              ["NFR-DLR-PERF-001", "Radius search over 10,000 dealers", "p95 < 100 ms"],
              ["NFR-MKT-PERF-001", "Daily ingestion run for all in-scope series", "< 10 minutes"]], NW),
          H2("6.2 Scalability (SCAL)"), T(NH, [
              ["NFR-PLT-SCAL-001", "Concurrent users on reference environment", "100 virtual users, error rate < 1%"],
              ["NFR-PLT-SCAL-002", "Business services are stateless and can run as multiple replicas", "Load test passes with 2 replicas per service"],
              ["NFR-PLT-SCAL-003", "Kafka topics partitioned by key so ordering holds per conversation, series or user", "Ordering tests pass with ≥ 3 partitions"]], NW),
          H2("6.3 Reliability (REL)"), T(NH, [
              ["NFR-PLT-REL-001", "Kafka consumers are idempotent", "Replaying a topic creates no duplicate effects"],
              ["NFR-PLT-REL-002", "Transient failures are retried with exponential backoff; exhausted messages go to a dead-letter topic", "Failure-injection test shows retry then DLT"],
              ["NFR-PLT-REL-003", "Inter-service calls use timeouts and circuit breakers", "Breaker opens and recovers in test"],
              ["NFR-PLT-REL-004", "Graceful degradation: LLM down → retrieved sources only; TTS down → text; forecasting down → last published forecast", "Each scenario verified"],
              ["NFR-PLT-REL-005", "No lost events between database writes and Kafka (transactional outbox)", "Crash test loses no events"],
              ["NFR-MKT-REL-001", "Zero duplicate market records under retry and replay", "Duplicate count = 0"],
              ["NFR-PLT-REL-006", "Every service exposes liveness and readiness endpoints", "Compose health checks use them"]], NW),
          H2("6.4 Security (SEC)"), T(NH, [
              ["NFR-PLT-SEC-001", "Short-lived access tokens with rotating refresh tokens", "Lifetimes per BR-IDN-003"],
              ["NFR-PLT-SEC-002", "Role-based access enforced at gateway and inside each service", "Authorization test matrix passes"],
              ["NFR-PLT-SEC-003", "OWASP Top 10 risks addressed", "Checklist in AGN-DOC-20 complete"],
              ["NFR-PLT-SEC-004", "Rate limiting per user and per IP at the gateway", "BR-PLT-001 limits enforced in test"],
              ["NFR-PLT-SEC-005", "Uploads validated by type, size and content; images re-encoded", "Malicious file tests rejected"],
              ["NFR-PLT-SEC-006", "Passwords hashed with Argon2id; no secrets committed to the repository", "Secret scan passes in CI"],
              ["NFR-PLT-SEC-007", "No unresolved critical or high vulnerabilities in dependencies or images at release", "Scan report attached to release"],
              ["NFR-PLT-SEC-008", "Location shown to other users only at district level unless the user opts in", "Privacy tests pass"]], NW),
          H2("6.5 Usability and accessibility (USE)"), T(NH, [
              ["NFR-PLT-USE-001", "Full UI in all 5 languages", "No untranslated strings in release build"],
              ["NFR-PLT-USE-002", "Voice input reachable from the home screen in one tap", "Usability check"],
              ["NFR-PLT-USE-003", "WCAG 2.1 AA", "Automated and manual audit"],
              ["NFR-PLT-USE-004", "Layouts work from 360 px width", "Playwright mobile viewport tests"],
              ["NFR-PLT-USE-005", "First load on simulated 4G", "< 3 s; images compressed on device before upload"]], NW),
          H2("6.6 Maintainability (MNT)"), T(NH, [
              ["NFR-PLT-MNT-001", "Unit and integration test coverage of core services", "≥ 85%"],
              ["NFR-PLT-MNT-002", "All services follow the shared service template", "Template conformance check in CI"],
              ["NFR-PLT-MNT-003", "APIs and event schemas are versioned and backward compatible within a major version", "Contract tests pass"],
              ["NFR-PLT-MNT-004", "Every database migration is reversible", "Upgrade-downgrade-upgrade test in CI"],
              ["NFR-PLT-MNT-005", "Semantic versioning and generated changelog for every service", "Release checklist"],
              ["NFR-PLT-MNT-006", "Significant decisions recorded as ADRs", "ADR index current"]], NW),
          H2("6.7 AI and ML quality (AIQ)"), T(NH, [
              ["NFR-AST-AIQ-001", "Retrieval Recall@5 on curated question set", "≥ 85%"],
              ["NFR-AST-AIQ-002", "Answer faithfulness to retrieved sources", "≥ 0.90 (automatic judge plus human sample)"],
              ["NFR-AST-AIQ-003", "Factual answers with a supporting citation", "100% of evaluation set"],
              ["NFR-DIS-AIQ-001", "Macro F1 on held-out test set", "≥ 90%"],
              ["NFR-DIS-AIQ-002", "Macro F1 on field-style test set", "≥ 75%, reported separately"],
              ["NFR-DIS-AIQ-003", "Non-leaf images rejected by gate", "≥ 95%"],
              ["NFR-DIS-AIQ-004", "Calibration (expected calibration error)", "≤ 0.05 after calibration"],
              ["NFR-MKT-AIQ-001", "Production forecasts beat seasonal naive", "MASE < 1 on ≥ 80% of series"],
              ["NFR-MKT-AIQ-002", "Prediction interval coverage", "80% interval covers 75–85% of backtest actuals"],
              ["NFR-VOX-AIQ-001", "Speech and translation quality per language", "Baseline WER and chrF measured; targets fixed in AGN-DOC-15"],
              ["NFR-PLT-AIQ-001", "Every model has a model card, version, checksum and licence entry", "Model inventory complete"]], NW),
          H2("6.8 Observability (OBS)"), T(NH, [
              ["NFR-PLT-OBS-001", "Correlation ID carried through HTTP, gRPC and Kafka headers", "Trace shows full path"],
              ["NFR-PLT-OBS-002", "Structured JSON logs with service, version, level and correlation ID", "Log schema check"],
              ["NFR-PLT-OBS-003", "Rate, errors and duration metrics for every endpoint and consumer", "Grafana dashboard per service"],
              ["NFR-PLT-OBS-004", "Model metrics: latency, confidence distribution, fallback rate", "Dashboard per model-serving service"],
              ["NFR-PLT-OBS-005", "Kafka consumer lag visible", "Lag panel and alert rule"]], NW),
          PageBreak()]

# 7 Model inventory ---------------------------------------------
story += [H1("7. Model Inventory Requirements"),
          P("Every model is downloaded from Hugging Face during setup, pinned by revision and checksum, stored in the "
            "local model store, and served only by its owning service. The inventory below is generated from the shared "
            "registry and reflects the decisions of AGN-DOC-13; candidate entries are confirmed by the evaluations in AGN-DOC-14 to 17."),
          T(["ID", "Purpose", "Model", "Licence", "Status", "Owning service"],
            [[k, v[0], v[1], v[2], v[8], v[6]] for k, v in MODELS.items()],
            [0.08, 0.15, 0.3, 0.12, 0.22, 0.13]),
          PageBreak(), H1("8. Release 1.0.0 Definition"),
          P("Platform release 1.0.0 is tagged when: all <b>Must</b> requirements pass their acceptance tests; all NFR "
            "targets marked for release are met or have an approved, recorded exception; every service and model has a "
            "version, changelog and model card where applicable; and the CI pipeline is green on main. No deployment step "
            "is part of the definition."),
          KeepTogether(T(["Module", "Must", "Should", "Could", "Total"],
            [["M0 IDN", "8", "2", "0", "10"], ["M1 AST", "7", "4", "1", "12"], ["M2 DIS", "9", "2", "0", "11"],
             ["M3 MKT", "14", "1", "1", "16"], ["M4 COM", "8", "3", "0", "11"], ["M5 DLR", "6", "2", "1", "9"],
             ["M6 MSG", "10", "5", "0", "15"], ["M7 VOX", "7", "1", "0", "8"], ["<b>Total</b>", "<b>69</b>", "<b>20</b>", "<b>3</b>", "<b>92</b>"]],
            [0.28, 0.18, 0.18, 0.18, 0.18], bold_first=True)),
          PageBreak()]

# 9 Traceability --------------------------------------------------
story += [H1("9. Objective Traceability"),
          T(["Objective (AGN-DOC-01)", "Satisfied by"],
            [["O-01 Grounded, cited answers", "FR-AST-003, 004, 007, 011; NFR-AST-AIQ-001 to 003"],
             ["O-02 Honest disease diagnosis", "FR-DIS-002 to 006; NFR-DIS-AIQ-001 to 004"],
             ["O-03 Explainable forecasts", "FR-MKT-009 to 013; NFR-MKT-AIQ-001, 002"],
             ["O-04 Usable without English or typing", "FR-IDN-005; FR-AST-001, 002; FR-VOX-001 to 008; NFR-PLT-USE-001, 002"],
             ["O-05 Recorded communication", "FR-MSG-001 to 015; FR-DIS-008; FR-DLR-007"],
             ["O-06 Independently evolvable services", "NFR-PLT-SCAL-002; NFR-PLT-MNT-002 to 005"],
             ["O-07 Demonstrable reliability", "NFR-PLT-REL-001 to 006; NFR-MKT-REL-001; FR-MKT-004"],
             ["O-08 Defensible engineering", "NFR-PLT-MNT-006; NFR-PLT-AIQ-001; FR-MKT-010, 012"]],
            [0.35, 0.65], bold_first=True),
          H1("10. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-PRD-01", "Exact markets per commodity after applying the selection rule to the archive", "AGN-DOC-17"],
             ["OQ-PRD-02", "Embedding and reranker for Kannada, Telugu and Tamil retrieval: BGE-M3 and bge-reranker-v2-m3 chosen (AGN-DOC-13); recall confirmed in", "AGN-DOC-14"],
             ["OQ-PRD-03", "Speech model for Kannada, Telugu and Tamil: IndicConformer-600M chosen over Whisper small (AGN-DOC-13); WER targets in", "AGN-DOC-15"],
             ["OQ-PRD-04", "Source and licence of the field-style disease test images", "AGN-DOC-16"],
             ["OQ-PRD-05", "Terms of use for archive and API data, recorded per source", "AGN-DOC-17"]],
            [0.14, 0.66, 0.2])]

build(doc, story)
print("ok")
