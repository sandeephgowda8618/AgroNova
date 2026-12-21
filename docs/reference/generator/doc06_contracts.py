import sys
from agn_style import *
from registry import SERVICES, EVENTS, ERR_PLATFORM, BR
import doc04_rules

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused6.pdf"
doc = AGNDoc(OUT, "AGN-DOC-06", "API and Event Contracts", "1.2", "20 December 2026", "Baseline")

# domain error codes from AGN-DOC-04
DOMAIN_ERR = {}
for r in doc04_rules.R:
    code, http, beh = r[7]
    if code != "—":
        for c in code.split("/"):
            DOMAIN_ERR[c.strip()] = (http.strip(), r[0])
ALL_ERR = set(DOMAIN_ERR) | set(ERR_PLATFORM)

P_, U_, F_, E_, D_, M_, A_ = "Public", "User", "Farmer", "Expert", "Dealer", "Moderator", "Admin"

# (svc, n, method, path, roles, purpose, traces, ok, errors)
EP = [
 # identity
 ("02", 1, "POST", "/api/v1/auth/register", P_, "Create account (Farmer role)", "FR-IDN-001; UC-IDN-01", "201", "IDN_DUPLICATE_ACCOUNT, IDN_WEAK_PASSWORD"),
 ("02", 2, "POST", "/api/v1/auth/login", P_, "Issue access and refresh tokens", "FR-IDN-002; UC-IDN-02", "200", "PLT_UNAUTHENTICATED, IDN_ACCOUNT_LOCKED"),
 ("02", 3, "POST", "/api/v1/auth/refresh", P_, "Rotate refresh token", "FR-IDN-002; BR-IDN-003", "200", "IDN_TOKEN_EXPIRED, IDN_TOKEN_REUSED"),
 ("02", 4, "POST", "/api/v1/auth/logout", U_, "Revoke refresh token (or all with ?all=true)", "FR-IDN-002", "204", "—"),
 ("02", 5, "POST", "/api/v1/auth/password-reset/request", P_, "Send reset token (same response always)", "FR-IDN-007; UC-IDN-06", "202", "PLT_RATE_LIMITED"),
 ("02", 6, "POST", "/api/v1/auth/password-reset/confirm", P_, "Set new password", "FR-IDN-007; BR-IDN-004", "204", "IDN_RESET_TOKEN_INVALID, IDN_WEAK_PASSWORD"),
 ("02", 7, "GET", "/api/v1/auth/jwks.json", P_, "Public signing keys for the gateway", "NFR-PLT-SEC-001", "200", "—"),
 ("02", 8, "DELETE", "/api/v1/users/me", U_, "Delete own account (password in body)", "FR-IDN-008; UC-IDN-08", "202", "IDN_CONFIRMATION_FAILED"),
 ("02", 9, "POST", "/api/v1/verifications", F_, "Apply for Expert or Dealer role", "FR-IDN-003, FR-DLR-002; UC-IDN-04", "201", "IDN_EVIDENCE_INVALID, PLT_CONFLICT"),
 ("02", 10, "GET", "/api/v1/verifications/me", U_, "Status of own applications", "UC-IDN-04", "200", "—"),
 ("02", 11, "GET", "/api/v1/admin/verifications", A_, "Pending queue, oldest first", "UC-IDN-05", "200", "—"),
 ("02", 12, "POST", "/api/v1/admin/verifications/{id}/decision", A_, "Approve or reject with reason", "FR-IDN-003; UC-IDN-05", "200", "PLT_CONFLICT"),
 ("02", 13, "PATCH", "/api/v1/admin/users/{id}/roles", A_, "Grant or remove Moderator", "FR-IDN-006; UC-IDN-07", "200", "PLT_FORBIDDEN"),
 ("02", 14, "POST", "/api/v1/admin/users/{id}/suspension", A_, "Suspend with reason", "FR-IDN-009; UC-IDN-07", "200", "PLT_FORBIDDEN"),
 ("02", 15, "DELETE", "/api/v1/admin/users/{id}/suspension", A_, "Reactivate", "FR-IDN-009", "204", "—"),
 ("02", 16, "GET", "/api/v1/admin/audit", A_, "Query audit log", "FR-IDN-010; BR-PLT-002", "200", "—"),
 # profile
 ("03", 1, "GET", "/api/v1/profiles/me", U_, "Own profile", "FR-IDN-004", "200", "—"),
 ("03", 2, "PATCH", "/api/v1/profiles/me", U_, "Update language, district, location, crops", "FR-IDN-004, FR-IDN-005; UC-IDN-03", "200", "PLT_VALIDATION_FAILED"),
 ("03", 3, "GET", "/api/v1/profiles/{user_id}", U_, "Public profile (district-level location)", "NFR-PLT-SEC-008", "200", "PLT_NOT_FOUND"),
 ("03", 4, "GET", "/api/v1/catalogue/crops", P_, "Crop catalogue with localised names", "FR-IDN-004", "200", "—"),
 ("03", 5, "GET", "/api/v1/catalogue/districts", P_, "States and districts", "FR-IDN-004", "200", "—"),
 # assistant
 ("04", 1, "POST", "/api/v1/assistant/sessions", U_, "Start a session", "FR-AST-005", "201", "—"),
 ("04", 2, "GET", "/api/v1/assistant/sessions", U_, "List own sessions", "FR-AST-005", "200", "—"),
 ("04", 3, "GET", "/api/v1/assistant/sessions/{id}", U_, "Turns with citations", "FR-AST-005", "200", "PLT_NOT_FOUND"),
 ("04", 4, "DELETE", "/api/v1/assistant/sessions/{id}", U_, "Delete session", "BR-AST-004", "204", "—"),
 ("04", 5, "POST", "/api/v1/assistant/sessions/{id}/ask", U_, "Ask by text or audio media_id; SSE stream response", "FR-AST-001 to 009, FR-VOX-001, 002, 006, 007, 008; UC-AST-01, 02, 03", "200 (SSE)", "AST_RATE_LIMITED, VOX_AUDIO_INVALID"),
 ("04", 6, "GET", "/api/v1/assistant/turns/{id}/audio", U_, "Spoken answer in session language", "FR-AST-002, FR-VOX-004; UC-VOX-03", "200", "PLT_SERVICE_UNAVAILABLE"),
 ("04", 7, "POST", "/api/v1/assistant/turns/{id}/rating", U_, "Rate an answer", "FR-AST-010; UC-AST-04", "204", "—"),
 ("04", 8, "GET", "/api/v1/admin/assistant/low-rated", f"{E_}, {A_}", "Review queue", "FR-AST-012; UC-AST-06", "200", "—"),
 ("04", 9, "POST", "/api/v1/admin/assistant/corrections", E_, "Submit correction for approval", "FR-AST-012; UC-AST-06", "201", "—"),
 # knowledge
 ("05", 1, "POST", "/api/v1/admin/knowledge/documents", A_, "Add document with metadata (media_id)", "FR-AST-011; UC-AST-05", "202", "AST_DOCUMENT_REJECTED"),
 ("05", 2, "GET", "/api/v1/admin/knowledge/documents", A_, "List with indexing status", "FR-AST-011", "200", "—"),
 ("05", 3, "GET", "/api/v1/admin/knowledge/documents/{id}", A_, "Document detail", "FR-AST-011", "200", "PLT_NOT_FOUND"),
 ("05", 4, "POST", "/api/v1/admin/knowledge/documents/{id}/retire", A_, "Retire document", "FR-AST-011", "200", "—"),
 ("05", 5, "POST", "/api/v1/admin/knowledge/reindex", A_, "Build new index version", "UC-AST-05", "202", "PLT_CONFLICT"),
 # disease
 ("08", 1, "POST", "/api/v1/diagnoses", U_, "Diagnose image (media_id, crop hint); result or queued", "FR-DIS-001 to 006, 010; UC-DIS-01", "201 / 202", "DIS_UNSUPPORTED_IMAGE, DIS_POOR_QUALITY, DIS_NOT_A_LEAF"),
 ("08", 2, "GET", "/api/v1/diagnoses", U_, "History, newest first", "FR-DIS-007; UC-DIS-02", "200", "—"),
 ("08", 3, "GET", "/api/v1/diagnoses/{id}", U_, "Result with guidance and citations", "FR-DIS-004, 006", "200", "PLT_NOT_FOUND"),
 ("08", 4, "GET", "/api/v1/diagnoses/{id}/guidance/audio", U_, "Spoken guidance", "FR-VOX-004; UC-VOX-03", "200", "PLT_SERVICE_UNAVAILABLE"),
 ("08", 5, "POST", "/api/v1/diagnoses/{id}/labels", f"{F_}, {E_}", "Confirm or correct", "FR-DIS-009; UC-DIS-04", "201", "PLT_FORBIDDEN"),
 ("08", 6, "PUT", "/api/v1/diagnoses/training-consent", U_, "Set training consent", "BR-DIS-004", "200", "—"),
 ("08", 7, "DELETE", "/api/v1/diagnoses/{id}", U_, "Delete a diagnosis", "BR-DIS-004", "204", "—"),
 ("08", 8, "GET", "/api/v1/admin/disease-models", A_, "Versions with evaluation metrics", "FR-DIS-011; UC-DIS-05", "200", "—"),
 ("08", 9, "POST", "/api/v1/admin/disease-models/{version}/promote", A_, "Promote candidate", "FR-DIS-011; BR-DIS-005", "200", "DIS_PROMOTION_REFUSED"),
 ("08", 10, "POST", "/api/v1/admin/disease-models/rollback", A_, "Roll back to previous version", "FR-DIS-011", "200", "PLT_CONFLICT"),
 # market
 ("09", 1, "GET", "/api/v1/markets", U_, "In-scope markets with location", "FR-MKT-007", "200", "—"),
 ("09", 2, "GET", "/api/v1/commodities", U_, "In-scope commodities", "FR-MKT-005", "200", "—"),
 ("09", 3, "GET", "/api/v1/prices/latest", U_, "Latest price and changes (commodity, market or near)", "FR-MKT-005, 014; UC-MKT-03", "200", "PLT_VALIDATION_FAILED"),
 ("09", 4, "GET", "/api/v1/prices/history", U_, "Daily, weekly or monthly aggregates", "FR-MKT-006; UC-MKT-03", "200", "PLT_VALIDATION_FAILED"),
 ("09", 5, "GET", "/api/v1/prices/compare", U_, "One commodity across markets", "FR-MKT-007; UC-MKT-04", "200", "—"),
 ("09", 6, "GET", "/api/v1/forecasts", U_, "Forecast with intervals and explanation", "FR-MKT-009, 011, 012; UC-MKT-08", "200", "PLT_NOT_FOUND"),
 ("09", 7, "GET", "/api/v1/alerts", F_, "Own alerts", "FR-MKT-008", "200", "—"),
 ("09", 8, "POST", "/api/v1/alerts", F_, "Create alert", "FR-MKT-008; UC-MKT-05", "201", "MKT_ALERT_LIMIT"),
 ("09", 9, "PATCH", "/api/v1/alerts/{id}", F_, "Edit or renew", "FR-MKT-008", "200", "—"),
 ("09", 10, "DELETE", "/api/v1/alerts/{id}", F_, "Delete alert", "FR-MKT-008", "204", "—"),
 ("09", 11, "GET", "/api/v1/admin/ingestion/runs", A_, "Runs with counts and status", "FR-MKT-001, 015", "200", "—"),
 ("09", 12, "POST", "/api/v1/admin/ingestion/replays", A_, "Backfill or replay a range", "FR-MKT-002, 004, 015; UC-MKT-02", "202", "PLT_CONFLICT"),
 ("09", 13, "GET", "/api/v1/admin/ingestion/quarantine", A_, "Quarantined records with reasons", "FR-MKT-003", "200", "—"),
 # forecasting
 ("10", 1, "GET", "/api/v1/admin/forecasting/runs", A_, "Training runs", "FR-MKT-013", "200", "—"),
 ("10", 2, "POST", "/api/v1/admin/forecasting/runs", A_, "Trigger a run", "UC-MKT-07", "202", "PLT_CONFLICT"),
 ("10", 3, "GET", "/api/v1/admin/forecasting/series/{id}/selection", A_, "Backtest and selection report", "FR-MKT-010", "200", "PLT_NOT_FOUND"),
 # community
 ("11", 1, "POST", "/api/v1/posts", U_, "Create post", "FR-COM-001, 008; UC-COM-01", "201", "COM_LIMIT_EXCEEDED"),
 ("11", 2, "GET", "/api/v1/posts", U_, "Feed (sort, crop, district, language, cursor)", "FR-COM-004; UC-COM-04", "200", "—"),
 ("11", 3, "GET", "/api/v1/posts/search", U_, "Full-text search", "FR-COM-005; UC-COM-04", "200", "—"),
 ("11", 4, "GET", "/api/v1/posts/{id}", U_, "Post with comments", "FR-COM-002", "200", "PLT_NOT_FOUND"),
 ("11", 5, "PATCH", "/api/v1/posts/{id}", U_, "Edit own post", "FR-COM-010; BR-COM-003", "200", "COM_EDIT_WINDOW_CLOSED"),
 ("11", 6, "DELETE", "/api/v1/posts/{id}", U_, "Delete own post", "FR-COM-010", "204", "PLT_FORBIDDEN"),
 ("11", 7, "GET", "/api/v1/posts/{id}/translation", U_, "Translated post (?lang=)", "FR-COM-011, FR-VOX-003, 005; UC-COM-08", "200", "PLT_SERVICE_UNAVAILABLE"),
 ("11", 8, "POST", "/api/v1/posts/{id}/comments", U_, "Comment or reply", "FR-COM-002; UC-COM-02", "201", "COM_LIMIT_EXCEEDED"),
 ("11", 9, "PATCH", "/api/v1/comments/{id}", U_, "Edit own comment", "FR-COM-010", "200", "COM_EDIT_WINDOW_CLOSED"),
 ("11", 10, "DELETE", "/api/v1/comments/{id}", U_, "Delete own comment", "FR-COM-010", "204", "—"),
 ("11", 11, "PUT", "/api/v1/votes", U_, "Set, change or clear vote", "FR-COM-003; UC-COM-03", "200", "COM_SELF_VOTE"),
 ("11", 12, "POST", "/api/v1/comments/{id}/verification", E_, "Verify an answer", "FR-COM-006; UC-COM-05", "201", "COM_VERIFY_FORBIDDEN"),
 ("11", 13, "DELETE", "/api/v1/comments/{id}/verification", f"{E_}, {M_}", "Revoke verification", "BR-COM-004", "204", "PLT_FORBIDDEN"),
 ("11", 14, "POST", "/api/v1/reports", U_, "Report post, comment, message or dealer", "FR-COM-007, FR-MSG-012, FR-DLR-008; UC-COM-06", "201", "COM_ALREADY_REPORTED"),
 ("11", 15, "GET", "/api/v1/moderation/queue", M_, "Reported and held items", "FR-COM-007; UC-COM-07", "200", "—"),
 ("11", 16, "POST", "/api/v1/moderation/actions", M_, "Dismiss, hide, restore, sanction", "FR-COM-007; UC-COM-07", "201", "PLT_CONFLICT"),
 # dealer
 ("12", 1, "GET", "/api/v1/dealers/search", U_, "Radius search with ranking", "FR-DLR-003, 004, 005; UC-DLR-02", "200", "DLR_INVALID_RADIUS"),
 ("12", 2, "GET", "/api/v1/dealers/{id}", U_, "Dealer listing", "FR-DLR-001", "200", "PLT_NOT_FOUND"),
 ("12", 3, "GET", "/api/v1/dealers/me", D_, "Own shop", "FR-DLR-001; UC-DLR-01", "200", "—"),
 ("12", 4, "PUT", "/api/v1/dealers/me", D_, "Update shop profile and location", "FR-DLR-001; UC-DLR-01", "200", "PLT_VALIDATION_FAILED"),
 ("12", 5, "POST", "/api/v1/dealers/{id}/inquiries", F_, "Record inquiry before contacting", "FR-DLR-007, FR-MKT-016; UC-DLR-04", "201", "—"),
 ("12", 6, "GET", "/api/v1/dealers/{id}/reviews", U_, "Reviews and replies", "FR-DLR-006", "200", "—"),
 ("12", 7, "POST", "/api/v1/dealers/{id}/reviews", F_, "Create review", "FR-DLR-006; UC-DLR-03", "201", "DLR_REVIEW_NOT_ELIGIBLE"),
 ("12", 8, "PATCH", "/api/v1/reviews/{id}", F_, "Edit own review", "FR-DLR-006", "200", "PLT_FORBIDDEN"),
 ("12", 9, "POST", "/api/v1/reviews/{id}/reply", D_, "Public reply to review", "FR-DLR-009", "201", "PLT_CONFLICT"),
 # messaging
 ("13", 1, "GET", "/api/v1/conversations", U_, "List by last activity with unread counts", "FR-MSG-007; UC-MSG-03", "200", "—"),
 ("13", 2, "POST", "/api/v1/conversations", U_, "Get or create one-to-one conversation", "FR-MSG-001; UC-MSG-01", "200 / 201", "MSG_NOT_PERMITTED"),
 ("13", 3, "POST", "/api/v1/conversations/groups", f"{E_}, {A_}", "Create group", "FR-MSG-002; UC-MSG-04", "201", "MSG_GROUP_LIMIT"),
 ("13", 4, "PATCH", "/api/v1/conversations/{id}/participants", f"{E_}, {A_}", "Add or remove participants", "FR-MSG-002", "200", "MSG_GROUP_LIMIT, PLT_FORBIDDEN"),
 ("13", 5, "GET", "/api/v1/conversations/{id}/messages", U_, "History by sequence cursor", "FR-MSG-008", "200", "PLT_FORBIDDEN"),
 ("13", 6, "POST", "/api/v1/conversations/{id}/messages", U_, "Send (HTTP fallback to WebSocket)", "FR-MSG-003, 004, 006, 011, FR-DIS-008; UC-MSG-02, UC-DIS-03", "201", "MSG_NOT_PERMITTED, MSG_LIMIT_EXCEEDED"),
 ("13", 7, "PATCH", "/api/v1/messages/{id}", U_, "Edit own message", "FR-MSG-009; UC-MSG-05", "200", "MSG_WINDOW_CLOSED"),
 ("13", 8, "DELETE", "/api/v1/messages/{id}", U_, "Delete for me or everyone (?scope=)", "FR-MSG-009; UC-MSG-05", "204", "MSG_WINDOW_CLOSED"),
 ("13", 9, "POST", "/api/v1/conversations/{id}/read", U_, "Mark read up to sequence", "FR-MSG-005; UC-MSG-03", "204", "—"),
 ("13", 10, "GET", "/api/v1/experts/suggestions", U_, "Up to 5 experts for a crop", "BR-MSG-008; UC-DIS-03", "200", "—"),
 ("13", 11, "PUT", "/api/v1/blocks/{user_id}", U_, "Block user", "FR-MSG-010; UC-MSG-06", "204", "—"),
 ("13", 12, "DELETE", "/api/v1/blocks/{user_id}", U_, "Unblock user", "FR-MSG-010", "204", "—"),
 ("13", 13, "GET", "/ws", U_, "WebSocket upgrade (Section 6)", "FR-MSG-004, 005, 015", "101", "PLT_UNAUTHENTICATED"),
 # notification
 ("14", 1, "GET", "/api/v1/notifications", U_, "Notification centre", "FR-MSG-013, FR-COM-009; UC-MSG-07", "200", "—"),
 ("14", 2, "POST", "/api/v1/notifications/{id}/read", U_, "Mark one read", "FR-MSG-013", "204", "—"),
 ("14", 3, "POST", "/api/v1/notifications/read-all", U_, "Mark all read", "FR-MSG-013", "204", "—"),
 ("14", 4, "GET", "/api/v1/notifications/unread-count", U_, "Badge count", "FR-MSG-015", "200", "—"),
 ("14", 5, "GET", "/api/v1/notification-preferences", U_, "Preferences per type", "FR-MSG-014", "200", "—"),
 ("14", 6, "PUT", "/api/v1/notification-preferences", U_, "Update preferences", "FR-MSG-014; BR-MSG-007", "200", "PLT_VALIDATION_FAILED"),
 # media
 ("15", 1, "POST", "/api/v1/media/uploads", U_, "Start upload: purpose, type, size → presigned PUT URL", "FR-DIS-001, FR-COM-001, FR-MSG-003", "201", "DIS_UNSUPPORTED_IMAGE, VOX_AUDIO_INVALID, PLT_PAYLOAD_TOO_LARGE"),
 ("15", 2, "POST", "/api/v1/media/uploads/{id}/complete", U_, "Validate, re-encode, strip EXIF → media_id", "BR-DIS-001, BR-MSG-004", "200", "DIS_UNSUPPORTED_IMAGE, VOX_AUDIO_INVALID"),
 ("15", 3, "GET", "/api/v1/media/{id}", U_, "Redirect to short-lived signed URL", "—", "302", "PLT_FORBIDDEN, PLT_NOT_FOUND"),
 ("15", 4, "DELETE", "/api/v1/media/{id}", U_, "Delete own object", "BR-IDN-007", "204", "PLT_FORBIDDEN"),
]
API_IDS = {f"API-{s}-{n:03d}" for s, n, *_ in EP}

# gRPC: svc -> (package.Service, [(method, request, response, kind)])
GRPC = {
 "02": ("agronova.identity.v1.Identity", [("GetUserSummary", "user_id", "user_id, roles[], status, language", "unary")]),
 "03": ("agronova.profile.v1.Profile", [("GetProfile", "user_id", "Profile (language, district_code, crops[], expertise[])", "unary"),
                                        ("ListExperts", "crop_id, district_code, state_code, limit", "experts[] (user_id, crops[], district_code)", "unary")]),
 "05": ("agronova.knowledge.v1.Knowledge", [("Search", "query, language, filters{crop_ids, disease_code, district_code}, top_k", "passages[] (chunk_id, document_id, text, title, publisher, section, language, hybrid_score, rerank_score), index_version", "unary"),
                                            ("GetDocument", "document_id", "Document metadata", "unary")]),
 "06": ("agronova.llm.v1.LlmInference", [("Generate", "messages[] (role, content), max_tokens, temperature, stop[], seed", "stream of Token (text, index); final Completion (finish_reason, prompt_tokens, completion_tokens, model_version)", "server stream"),
                                         ("ModelInfo", "—", "model_id, revision, quantization, context_length", "unary")]),
 "07": ("agronova.speech.v1.Speech", [("Transcribe", "media_id, language_hint", "text, language, language_probability, confidence, duration_s, model_version", "unary"),
                                      ("DetectLanguage", "text", "language, probability", "unary"),
                                      ("Translate", "text, source_language, target_language, use_glossary", "text, pivoted, model_version", "unary"),
                                      ("Synthesize", "text, language, voice", "media_id, duration_s, model_version", "unary")]),
 "08": ("agronova.disease.v1.Disease", [("ListDiagnoses", "user_id, limit", "diagnoses[] (id, crop, top_class, confidence, outcome, created_at)", "unary"),
                                        ("GetDiagnosis", "diagnosis_id", "Diagnosis", "unary")]),
 "09": ("agronova.market.v1.MarketData", [("GetLatestPrice", "commodity_id, market_id | district_code", "modal, min, max, unit, arrivals_t, trade_date, stale, source", "unary"),
                                          ("GetSeries", "series_id, from_date, to_date, granularity, measure", "stream of Point (period, value, observed)", "server stream")]),
 "13": ("agronova.messaging.v1.Messaging", [("HasDealerReplied", "farmer_id, dealer_id", "replied (bool)", "unary")]),
 "15": ("agronova.media.v1.Media", [("GetObject", "media_id", "stream of Chunk (bytes); metadata (content_type, size)", "server stream"),
                                    ("GetSignedUrl", "media_id, ttl_s", "url, expires_at", "unary"),
                                    ("DeleteObject", "media_id", "deleted (bool)", "unary")]),
}

PAYLOAD = {
 "identity.user.registered.v1": "user_id, roles[], status, language, identity_version, registered_at",
 "identity.role.changed.v1": "user_id, roles[], status, identity_version, changed_by, reason",
 "identity.verification.decided.v1": "user_id, application_id, role, decision (approved | rejected), reason, licence_expiry?, categories[]?",
 "identity.user.suspended.v1": "user_id, roles[], status, identity_version, suspended (bool), until?, reason",
 "identity.user.deleted.v1": "user_id, identity_version, deleted_at",
 "profile.profile.updated.v1": "user_id, profile_version, language, state_code, district_code, crop_ids[], expertise_crop_ids[]",
 "platform.audit.recorded.v1": "actor_id, actor_role, action, target_type, target_id, outcome, reason?, occurred_at",
 "knowledge.document.added.v1": "document_id, media_id, language, crop_ids[], publisher",
 "knowledge.document.indexed.v1": "document_id, index_version, chunk_count",
 "knowledge.document.retired.v1": "document_id, index_version",
 "disease.diagnosis.requested.v1": "diagnosis_id, user_id, media_id, crop_hint?",
 "disease.diagnosis.completed.v1": "diagnosis_id, user_id, outcome (diagnosed | unsure | healthy | rejected), top_class?, confidence?, model_version",
 "disease.model.promoted.v1": "model_name, version, previous_version, action (promote | rollback)",
 "market.price.ingested.v1": "series_id, commodity_id, market_id, run_id, trade_dates[], latest {trade_date, modal, min, max, arrivals_t}",
 "market.ingestion.completed.v1": "run_id, source, status, records_in, upserted, unchanged, quarantined, started_at, finished_at",
 "market.alert.triggered.v1": "alert_id, user_id, series_id, direction, threshold, price, trade_date",
 "forecast.forecast.published.v1": "series_id, kind (price | arrival | demand), granularity, model, model_version, trained_at, mase, baseline (bool), horizon[] {period, mean, lo80, hi80, lo95, hi95}",
 "community.comment.created.v1": "comment_id, post_id, parent_id?, author_id, post_author_id, parent_author_id?",
 "community.answer.verified.v1": "comment_id, post_id, expert_id, post_author_id, comment_author_id",
 "community.content.moderated.v1": "target_type, target_id, author_id, action, sanction?, moderator_id, reason",
 "dealer.inquiry.recorded.v1": "inquiry_id, dealer_id, farmer_id, category, district_code, occurred_at",
 "dealer.review.created.v1": "review_id, dealer_id, farmer_id, rating",
 "messaging.message.sent.v1": "message_id, conversation_id, seq, sender_id, type, recipient_ids[], offline_recipient_ids[], media_id?",
 "messaging.message.transcribed.v1": "message_id, conversation_id, transcript, language, confidence",
 "notification.notification.created.v1": "notification_id, user_id, type, title, body, link, created_at, unread_count",
}
assert set(PAYLOAD) == set(EVENTS), set(PAYLOAD) ^ set(EVENTS)
for s, n, m, p, r, pu, t, ok, errs in EP:
    for e in errs.split(", "):
        assert e == "—" or e in ALL_ERR, e


def code(txt):
    """Monospace block for JSON/proto examples."""
    total = A4[0] - 40*mm
    st = ParagraphStyle("code", fontName="Mono", fontSize=7.4, leading=9.6, textColor=INK)
    body = txt.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return KeepTogether([t, SP(6)])


M = lambda s: f"<font name='Mono' size='7.4'>{s}</font>"

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: conventions, error model, {len(EP)} REST endpoints, SSE and WebSocket protocols, {sum(len(v[1]) for v in GRPC.values())} gRPC methods, {len(EVENTS)} event contracts, compatibility rules"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Enum serialisation rule added (lower_snake_case on the wire, UPPER_CASE in PostgreSQL, AGN-DOC-08); WebSocket receipt example corrected"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Identity events that feed replicas carry the full replicated fields (roles, status) and identity_version; profile.profile.updated carries profile_version (AGN-DOC-18)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document is the contract between the web client and the platform, between services, and between "
            "event producers and consumers. Machine-readable sources of truth live in the repository (contracts/openapi, "
            "contracts/proto, contracts/events); this document describes them and fixes the conventions they follow."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04 Business Rules Catalogue", "Domain error codes and limits"],
             ["AGN-DOC-05 Microservices Architecture", "Services, ports, sync call matrix, event catalogue (ADR-004, ADR-006)"],
             ["AGN-DOC-07 Sequence and State Diagrams", "Shows these contracts in use"],
             ["AGN-DOC-11 Caching and Event Broker Design", "Topic partitions, retention, consumer groups"],
             ["AGN-DOC-20 Security and Authorization Design", "Token formats and role enforcement"]],
            [0.38, 0.62]),
          PageBreak()]

story += [H1("2. Versioning and Compatibility"),
          T(["Contract", "Version marker", "Compatible changes", "Breaking changes", "CI gate"],
            [["REST (OpenAPI 3.1)", "Path: /api/v1", "Add endpoint, optional field, enum value consumers tolerate", "Remove or rename field or endpoint, change type, make optional field required", "Spectral lint; oasdiff breaking check"],
             ["gRPC (proto3)", "Package: agronova.&lt;svc&gt;.v1", "Add field with new number, add method", "Reuse or change field number or type, remove method", "buf lint; buf breaking"],
             ["Events (JSON Schema)", "Name suffix: .v1", "Add optional field", "Remove or rename field, change type or meaning", "Schema compatibility check (backward)"]],
            [0.15, 0.15, 0.24, 0.26, 0.2]),
          H2("2.1 Breaking changes"),
          P("A breaking change creates a new version (/api/v2, package .v2, event .v2) alongside the old one. The old "
            "version is marked deprecated with Deprecation and Sunset headers (REST) or a deprecated option (proto), and "
            "is removed after two minor platform releases once no consumer remains. For events, the producer publishes "
            "both versions until every consumer has migrated. Contract versions are independent of service versions "
            "(AGN-DOC-21)."),
          H2("2.2 Tolerant readers"),
          P("Every client and consumer ignores unknown fields and unknown enum values (mapping them to an \u201cunknown\u201d "
            "case), so additive changes never break them."),
          PageBreak()]

story += [H1("3. REST Conventions"),
          T(["Topic", "Convention"],
            [["Base and format", "https://&lt;host&gt;/api/v1/…; JSON; UTF-8; field names snake_case"],
             ["Identifiers", "UUID v7 strings; never sequential integers"],
             ["Time", "RFC 3339 in UTC (2026-12-20T12:30:00Z); trade dates as YYYY-MM-DD in IST"],
             ["Enumerations", "lower_snake_case values on the wire (price_alert, read, queued); stored UPPER_CASE in PostgreSQL enums (AGN-DOC-08 §16)"],
             ["Units", "Prices in INR per quintal with unit field \"INR/quintal\"; arrivals in tonnes; distances in km"],
             ["Authentication", "Authorization: Bearer &lt;access token&gt;; the gateway validates and forwards X-User-Id and X-User-Roles"],
             ["Language", "Accept-Language (en, hi, kn, te, ta); defaults to profile language"],
             ["Correlation", "X-Request-ID set by gateway, echoed in responses, logs, traces and error bodies"],
             ["Pagination", "Cursor based: ?limit=20&amp;cursor=… ; response {\"items\": […], \"next_cursor\": \"…\" | null}; limit 1–100"],
             ["Filtering and sorting", "Explicit query parameters per endpoint (?crop=…&amp;sort=top); no generic query language"],
             ["Idempotency", "Creating POSTs accept Idempotency-Key (UUID); same key and body within 24 h returns the original response; different body returns PLT_IDEMPOTENCY_MISMATCH. Messages use client_message_id instead"],
             ["Concurrency", "Mutable resources return ETag; PATCH and PUT accept If-Match; mismatch returns PLT_CONFLICT"],
             ["Rate limits", "RateLimit-Limit, RateLimit-Remaining, Retry-After on 429"],
             ["Uploads", "Two-step via media-service: start upload → PUT to presigned URL → complete → media_id used by other endpoints"],
             ["Long operations", "202 Accepted with resource ID; completion signalled by notification and visible on GET"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]

story += [H1("4. Error Model"),
          P("Every non-2xx REST response uses one body shape. The code is stable and machine-readable; the message is "
            "localised to the request language and safe to show; details list field-level problems."),
          code('''HTTP/1.1 422 Unprocessable Entity
Content-Type: application/problem+json
X-Request-ID: 01JFZ8Q4V6S8N1J7W2K3M4P5Q6

{
  "error": {
    "code": "DIS_POOR_QUALITY",
    "message": "The photo is too blurred. Hold the phone steady and retake it.",
    "http_status": 422,
    "details": [{"field": "media_id", "reason": "BLURRED"}],
    "rule": "BR-DIS-002",
    "request_id": "01JFZ8Q4V6S8N1J7W2K3M4P5Q6"
  }
}'''),
          H2("4.1 Platform error codes"),
          T(["Code", "HTTP", "Meaning"], [[M(k), v[0], v[1]] for k, v in ERR_PLATFORM.items()], [0.4, 0.1, 0.5]),
          H2("4.2 Domain error codes"),
          P("Defined by the rules of AGN-DOC-04; listed here with their HTTP status."),
          T(["Code", "HTTP", "Rule"], [[M(k), v[0], v[1]] for k, v in sorted(DOMAIN_ERR.items())], [0.45, 0.2, 0.35]),
          H2("4.3 gRPC status mapping"),
          P("gRPC errors carry the same code in google.rpc.ErrorInfo (reason = code, domain = agronova). The gateway-facing "
            "service maps them to HTTP:"),
          T(["gRPC status", "HTTP", "Typical code"],
            [["INVALID_ARGUMENT", "422", "PLT_VALIDATION_FAILED or domain code"], ["UNAUTHENTICATED", "401", "PLT_UNAUTHENTICATED"],
             ["PERMISSION_DENIED", "403", "PLT_FORBIDDEN or domain code"], ["NOT_FOUND", "404", "PLT_NOT_FOUND"],
             ["ALREADY_EXISTS, ABORTED, FAILED_PRECONDITION", "409", "PLT_CONFLICT or domain code"],
             ["RESOURCE_EXHAUSTED", "429 or 503", "PLT_RATE_LIMITED (quota) or PLT_SERVICE_UNAVAILABLE (queue full)"],
             ["UNAVAILABLE", "503", "PLT_SERVICE_UNAVAILABLE"], ["DEADLINE_EXCEEDED", "504", "PLT_TIMEOUT"], ["INTERNAL, UNKNOWN", "500", "PLT_INTERNAL"]],
            [0.4, 0.15, 0.45]),
          PageBreak()]

story += [H1("5. REST Endpoint Catalogue"),
          P("Endpoint IDs follow API-&lt;SVC&gt;-nnn (AGN-DOC-01). Roles: Public (no token), User (any authenticated "
            "role), or the named role. Administrators may also call every User endpoint. Full schemas are in "
            "contracts/openapi/&lt;service&gt;.yaml.")]
for sid in [k[4:] for k in SERVICES]:
    rows = [r for r in EP if r[0] == sid]
    if not rows: continue
    story += [H2(f"5.{int(sid)} SVC-{sid} {SERVICES['SVC-' + sid][0]}"),
              T(["ID", "Endpoint", "Roles", "Purpose · traces", "Success · errors"],
                [[f"<font size='7.6'>API-{s}-{n:03d}</font>", f"<b>{m}</b> {M(p)}", r, f"{pu}<br/><font size='7' color='#5E6762'>{t}</font>",
                  f"{ok}<br/><font size='6.4' color='#5E6762'>{errs.replace(', ', '<br/>')}</font>"] for s, n, m, p, r, pu, t, ok, errs in rows],
                [0.115, 0.305, 0.085, 0.255, 0.24])]
story += [NOTE("SVC-06 llm-inference-service and SVC-07 speech-language-service expose no client routes (ADR-008). "
               "Clients reach speech features through the owning service: API-04-005 and 006, API-08-004, API-11-007.", "Model-serving services"),
          PageBreak()]

story += [H1("6. Streaming and Real-time Protocols"),
          H2("6.1 Assistant answers (Server-Sent Events, API-04-005)"),
          T(["Event", "Data", "When"],
            [["meta", "turn_id, language, transcript?, transcript_confidence?, needs_confirmation (BR-VOX-002)", "First event"],
             ["token", "text", "Repeated while generating"],
             ["citation", "index, document_id, title, publisher, section", "After the sentence it supports"],
             ["fallback", "reason (low_relevance | safety | llm_unavailable), sources[]", "Instead of tokens when BR-AST-001, 003 or degradation applies"],
             ["done", "turn_id, model_version, citations_count, audio_url", "Last event on success"],
             ["error", "Standard error body", "Terminal failure"]],
            [0.14, 0.56, 0.3]),
          code('''event: meta
data: {"turn_id":"01JFZ9...","language":"en","needs_confirmation":false}

event: token
data: {"text":"For tomato late blight, "}

event: citation
data: {"index":1,"document_id":"01JF...","title":"Tomato IPM Package","publisher":"ICAR-IIHR","section":"4.2"}

event: done
data: {"turn_id":"01JFZ9...","model_version":"qwen3-1.7b-q4_k_m@1.0.0","citations_count":2,"audio_url":"/api/v1/assistant/turns/01JFZ9.../audio"}'''),
          H2("6.2 WebSocket protocol (API-13-013)"),
          P("One connection per client at wss://&lt;host&gt;/ws?token=&lt;access token&gt;. Frames are JSON objects with "
            "a type field. The server sends ping every 25 s; the client reconnects with exponential backoff and resumes "
            "with hello."),
          T(["Direction", "Type", "Fields", "Purpose"],
            [["C → S", "hello", "cursors {conversation_id: last_seq}", "Resume; server sends missed messages in order"],
             ["C → S", "send", "client_message_id, conversation_id, message_type, text?, media_id?, card?", "Send message (FR-MSG-006)"],
             ["S → C", "ack", "client_message_id, message_id, seq, sent_at", "Message stored (SENT)"],
             ["S → C", "message", "message_id, conversation_id, seq, sender_id, message_type, content, sent_at", "Incoming message"],
             ["C → S", "delivered", "conversation_id, up_to_seq", "Delivery receipt"],
             ["C → S", "read", "conversation_id, up_to_seq", "Read receipt"],
             ["S → C", "receipt", "conversation_id, user_id, state, up_to_seq", "Receipt for sender (BR-MSG-005)"],
             ["S → C", "message_updated", "message_id, edited_text? or tombstone", "Edit or delete (FR-MSG-009)"],
             ["S → C", "transcript", "message_id, transcript, language", "Voice note transcribed"],
             ["S → C", "notification", "notification_id, type, title, body, link, unread_count", "From notification.notification.created.v1"],
             ["S → C", "error", "code, message, client_message_id?", "Rejected frame"],
             ["both", "ping / pong", "—", "Keep-alive"]],
            [0.1, 0.15, 0.43, 0.32]),
          code('''{"type":"send","client_message_id":"9b1c...","conversation_id":"01JF...","message_type":"text","text":"Leaves have brown spots"}
{"type":"ack","client_message_id":"9b1c...","message_id":"01JG...","seq":42,"sent_at":"2026-12-20T12:31:05Z"}
{"type":"receipt","conversation_id":"01JF...","user_id":"01JE...","state":"read","up_to_seq":42}'''),
          PageBreak()]

story += [H1("7. gRPC Contracts"),
          P("Internal only (ADR-004). Every call carries a deadline (AGN-DOC-05 Section 6.1) and metadata "
            "x-request-id, traceparent, x-caller-service and the caller's service credential (AGN-DOC-20)."),
          T(["Service", "Method", "Request", "Response", "Kind"],
            [[f"SVC-{k} {v[0]}", m, rq, rs, kd] for k, v in GRPC.items() for (m, rq, rs, kd) in v[1]],
            [0.22, 0.13, 0.25, 0.3, 0.1]),
          H2("7.1 Example definition"),
          code('''syntax = "proto3";
package agronova.llm.v1;

service LlmInference {
  rpc Generate(GenerateRequest) returns (stream GenerateChunk);
  rpc ModelInfo(ModelInfoRequest) returns (ModelInfoResponse);
}

message ChatMessage { string role = 1; string content = 2; }
message GenerateRequest {
  repeated ChatMessage messages = 1;
  int32 max_tokens = 2;
  float temperature = 3;
  repeated string stop = 4;
  int64 seed = 5;
}
message GenerateChunk {
  oneof kind { Token token = 1; Completion completion = 2; }
}
message Token { string text = 1; int32 index = 2; }
message Completion {
  string finish_reason = 1; int32 prompt_tokens = 2;
  int32 completion_tokens = 3; string model_version = 4;
}'''),
          PageBreak()]

story += [H1("8. Event Contracts"),
          H2("8.1 Envelope (CloudEvents 1.0, ADR-006)"),
          T(["Attribute", "Value"],
            [["specversion", "1.0"], ["id", "UUID v7, unique per event; consumers de-duplicate on it (ADR-005)"],
             ["type", "Event name, e.g. market.price.ingested.v1 (also the topic name)"], ["source", "/services/&lt;service-name&gt;"],
             ["subject", "Primary entity ID (equals the partition key value)"], ["time", "RFC 3339 UTC when the change was committed"],
             ["datacontenttype", "application/json"], ["dataschema", "contracts/events/&lt;event-name&gt;.json"],
             ["traceparent (extension)", "W3C trace context of the originating request"], ["correlationid (extension)", "X-Request-ID of the originating request"]],
            [0.3, 0.7], bold_first=True),
          code('''{
  "specversion": "1.0",
  "id": "01JFZB2N7XQ4T5Y6U7I8O9P0AS",
  "type": "market.alert.triggered.v1",
  "source": "/services/market-data-service",
  "subject": "01JEUSER0000000000000000AA",
  "time": "2026-12-20T03:15:22Z",
  "datacontenttype": "application/json",
  "dataschema": "contracts/events/market.alert.triggered.v1.json",
  "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
  "correlationid": "01JFZB2M...",
  "data": {"alert_id": "01JF...", "user_id": "01JEUSER0000000000000000AA",
           "series_id": "onion:KA-hubballi:modal", "direction": "above",
           "threshold": 2400, "price": 2450, "trade_date": "2026-12-19"}
}'''),
          H2("8.2 Event payloads"),
          P("Fields marked ? are optional. Kafka record key = the partition key; Kafka headers repeat type, id and traceparent."),
          T(["Event", "Key", "Payload (data)", "Producer → consumers"],
            [[M(e), EVENTS[e][1], PAYLOAD[e], f"{EVENTS[e][0]} → {', '.join(EVENTS[e][2])}"] for e in EVENTS],
            [0.3, 0.12, 0.38, 0.2]),
          H2("8.3 Producer and consumer obligations"),
          T(["Party", "Obligation"],
            [["Producer", "Publish only via the transactional outbox; validate payload against its JSON Schema before writing the outbox row; never publish another service's event type"],
             ["Consumer", "Record processed event IDs in its own processed_events table in the same transaction as its effect; ignore unknown fields; send poison messages to &lt;topic&gt;.dlt after retries (AGN-DOC-11, AGN-DOC-19)"],
             ["Both", "Propagate traceparent and correlationid; never rely on cross-partition ordering"]],
            [0.15, 0.85], bold_first=True),
          PageBreak()]

story += [H1("9. Contract Testing"),
          T(["Layer", "Tool", "What it proves"],
            [["OpenAPI lint", "Spectral with AgroNova ruleset", "Conventions in Section 3 (snake_case, error schema, pagination shape)"],
             ["REST breaking changes", "oasdiff against main", "No incompatible change within /api/v1"],
             ["Proto", "buf lint and buf breaking", "Style and wire compatibility"],
             ["Event schemas", "JSON Schema backward-compatibility check", "New schema still accepts old payloads"],
             ["Consumer-driven contracts", "Pact (HTTP for the web client; message pacts for Kafka consumers)", "Provider satisfies what each consumer actually uses"],
             ["Runtime validation", "Pydantic models generated from the contracts", "Requests, responses and event payloads match schemas in tests"]],
            [0.22, 0.33, 0.45]),
          H1("10. Requirement Coverage"),
          P("Every functional requirement with a client-visible effect maps to at least one endpoint or protocol frame "
            "above; platform-internal requirements map to gRPC methods or events. The trace column in Section 5 is the "
            "source for the full matrix in AGN-DOC-23."),
          H1("11. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-API-01", "Whether the web client needs offline queueing of messages beyond the WebSocket resume", "AGN-DOC-12"],
             ["OQ-API-02", "Service-to-service credential format (mTLS or signed service JWT)", "AGN-DOC-20"]],
            [0.13, 0.62, 0.25])]

if MAIN:
    build(doc, story)
    print("ok", len(EP))
