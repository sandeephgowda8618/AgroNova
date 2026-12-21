"""Single source of truth for AgroNova data structures.
Used by AGN-DOC-05 (owned data), AGN-DOC-08 (conceptual ER) and AGN-DOC-09 (relational design).
Column tuple: (name, type, nullable, constraint, note)
constraint: PK | FK:<table> | REF:<SVC>.<table> (logical, cross-service, no FK) | UQ | '' ; combinations joined by ' '.
"""
from registry import STATES

# ---------------------------------------------------------------- enums (DB values UPPER_CASE; JSON wire lower_snake_case)
ENUMS = dict(STATES)
ENUMS.update({
    "language": ["EN", "HI", "KN", "TE", "TA"],
    "user_role": ["FARMER", "EXPERT", "DEALER", "MODERATOR", "ADMIN"],
    "verification_role": ["EXPERT", "DEALER"],
    "input_mode": ["TEXT", "VOICE"],
    "turn_outcome": ["ANSWERED", "FALLBACK_LOW_RELEVANCE", "FALLBACK_SAFETY", "FALLBACK_LLM_UNAVAILABLE", "FAILED"],
    "correction_status": ["PENDING", "APPROVED", "REJECTED"],
    "index_version_status": ["BUILDING", "ACTIVE", "RETIRED"],
    "labeller_role": ["FARMER", "EXPERT"],
    "ingestion_kind": ["DAILY", "BACKFILL", "REPLAY"],
    "data_source": ["API", "ARCHIVE"],
    "series_measure": ["MODAL", "ARRIVALS"],
    "alert_direction": ["ABOVE", "BELOW"],
    "forecast_kind": ["PRICE", "ARRIVAL", "DEMAND"],
    "series_class": ["REGULAR", "INTERMITTENT"],
    "granularity": ["WEEKLY", "MONTHLY"],
    "training_trigger": ["SCHEDULE", "DRIFT", "MANUAL"],
    "training_run": ["CREATED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"],
    "vote_target": ["POST", "COMMENT"],
    "report_target": ["POST", "COMMENT", "MESSAGE", "DEALER"],
    "report_status": ["OPEN", "UPHELD", "DISMISSED"],
    "moderation_action": ["HIDE", "RESTORE", "DISMISS", "WARN", "SUSPEND_24H", "SUSPEND_7D", "ESCALATE"],
    "dealer_category": ["SEED", "FERTILISER", "PESTICIDE", "EQUIPMENT"],
    "dealer_status": ["ACTIVE", "HIDDEN"],
    "conversation_kind": ["DIRECT", "GROUP"],
    "participant_role": ["OWNER", "ADMIN", "MEMBER"],
    "message_type": ["TEXT", "IMAGE", "VOICE", "DIAGNOSIS_SHARE", "DEALER_CARD"],
    "notification_type": ["PRICE_ALERT", "REPLY", "VERIFICATION", "DIAGNOSIS", "MESSAGE", "MODERATION", "SECURITY"],
    "media_purpose": ["DIAGNOSIS_IMAGE", "COMMUNITY_IMAGE", "MESSAGE_IMAGE", "VOICE_NOTE", "ASSISTANT_AUDIO",
                      "VERIFICATION_DOCUMENT", "KNOWLEDGE_DOCUMENT", "TTS_AUDIO", "DEALER_PHOTO"],
    "upload_status": ["STARTED", "COMPLETED", "REJECTED", "EXPIRED"],
})

# purpose -> MinIO bucket (owned by media-service)
BUCKETS = {
    "DIAGNOSIS_IMAGE": "diagnosis-images", "COMMUNITY_IMAGE": "community-images", "MESSAGE_IMAGE": "message-media",
    "VOICE_NOTE": "message-media", "ASSISTANT_AUDIO": "assistant-audio", "VERIFICATION_DOCUMENT": "identity-docs",
    "KNOWLEDGE_DOCUMENT": "knowledge-docs", "TTS_AUDIO": "tts-cache", "DEALER_PHOTO": "dealer-photos",
}
assert set(BUCKETS) == set(ENUMS["media_purpose"])

U = "REF:SVC-02.users"
T = {}


def table(name, svc, concept, desc, cols, mutable=True, append_only=False, outbox=False, extra=None):
    T[name] = dict(svc=svc, concept=concept, desc=desc, cols=cols, mutable=mutable, append_only=append_only, extra=extra or [])


# ======================= SVC-02 identity (agn_identity)
table("users", "SVC-02", "User", "An account; identifiers, status and lockout state", [
    ("id", "uuid", False, "PK", "UUID v7"), ("mobile_e164", "varchar(16)", True, "UQ", "BR-IDN-001"),
    ("email", "citext", True, "UQ", "BR-IDN-001"), ("display_name", "varchar(80)", False, "", ""),
    ("preferred_language", "enum language", False, "", "default EN"), ("status", "enum account", False, "", "ST-01"),
    ("failed_login_count", "smallint", False, "", "BR-IDN-006"), ("locked_until", "timestamptz", True, "", "BR-IDN-006"),
    ("deleted_at", "timestamptz", True, "", "BR-IDN-007")],
    extra=["CHECK (mobile_e164 IS NOT NULL OR email IS NOT NULL)"])
table("credentials", "SVC-02", "Credential", "Password hash for a user", [
    ("user_id", "uuid", False, "PK FK:users", ""), ("password_hash", "text", False, "", "Argon2id"),
    ("password_changed_at", "timestamptz", False, "", "")])
table("refresh_tokens", "SVC-02", "Refresh token", "Single-use refresh token in a rotation family", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, "FK:users", ""), ("family_id", "uuid", False, "", "BR-IDN-003"),
    ("token_hash", "bytea", False, "UQ", "SHA-256"), ("expires_at", "timestamptz", False, "", "30 days"),
    ("used_at", "timestamptz", True, "", "reuse detection"), ("revoked_at", "timestamptz", True, "", ""),
    ("device_label", "varchar(80)", True, "", "")], mutable=False)
table("password_reset_tokens", "SVC-02", "Password reset token", "Single-use reset token", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, "FK:users", ""), ("token_hash", "bytea", False, "UQ", ""),
    ("expires_at", "timestamptz", False, "", "30 min, BR-IDN-004"), ("used_at", "timestamptz", True, "", "")], mutable=False)
table("role_assignments", "SVC-02", "Role assignment", "A role held by a user over time", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, "FK:users", ""), ("role", "enum user_role", False, "", ""),
    ("granted_by", "uuid", True, "FK:users", "null for self-registration"), ("granted_at", "timestamptz", False, "", ""),
    ("revoked_at", "timestamptz", True, "", "")], mutable=False,
    extra=["UNIQUE (user_id, role) WHERE revoked_at IS NULL"])
table("verification_applications", "SVC-02", "Verification application", "Expert or Dealer application and decision", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, "FK:users", ""), ("role_requested", "enum verification_role", False, "", ""),
    ("status", "enum verification_application", False, "", "ST-02"), ("evidence", "jsonb", False, "", "qualification, licence numbers, categories"),
    ("document_media_ids", "uuid[]", False, "REF:SVC-15.media_objects", "≤ 3, BR-IDN-005"), ("licence_expiry", "date", True, "", "Dealer only"),
    ("decided_by", "uuid", True, "FK:users", ""), ("decision_reason", "text", True, "", "required on reject"), ("decided_at", "timestamptz", True, "", "")],
    extra=["UNIQUE (user_id) WHERE status = 'PENDING'"])
table("audit_log", "SVC-02", "Audit entry", "Append-only record of audited actions (BR-PLT-002, ADR-014)", [
    ("id", "uuid", False, "PK", "event id"), ("actor_id", "uuid", True, "FK:users", "pseudonymised after deletion"), ("actor_role", "enum user_role", True, "", ""),
    ("action", "varchar(60)", False, "", ""), ("target_type", "varchar(40)", False, "", ""), ("target_id", "varchar(80)", False, "", ""),
    ("outcome", "varchar(20)", False, "", ""), ("reason", "text", True, "", ""), ("correlation_id", "varchar(40)", True, "", ""),
    ("source_service", "varchar(40)", False, "", ""), ("occurred_at", "timestamptz", False, "", "partition key")], mutable=False, append_only=True)

# ======================= SVC-03 profile (agn_profile)
table("crops", "SVC-03", "Crop", "Crop catalogue (reference data)", [
    ("code", "varchar(30)", False, "PK", "e.g. tomato"), ("names", "jsonb", False, "", "per language"),
    ("in_disease_scope", "boolean", False, "", "AGN-DOC-02 §4.1"), ("in_market_scope", "boolean", False, "", ""),
    ("agmarknet_commodity_id", "int", True, "", "")])
table("districts", "SVC-03", "District", "States and districts (reference data)", [
    ("code", "varchar(8)", False, "PK", "LGD code"), ("state_code", "varchar(4)", False, "", ""), ("names", "jsonb", False, "", ""),
    ("centroid", "geography(Point,4326)", False, "", "")])
table("profiles", "SVC-03", "Profile", "Personal and farming profile of a user", [
    ("user_id", "uuid", False, "PK " + U, ""), ("display_name", "varchar(80)", False, "", ""), ("preferred_language", "enum language", False, "", ""),
    ("district_code", "varchar(8)", True, "FK:districts", ""), ("location", "geography(Point,4326)", True, "", "optional"),
    ("share_exact_location", "boolean", False, "", "NFR-PLT-SEC-008, default false"), ("land_size_acres", "numeric(8,2)", True, "", ""),
    ("roles", "enum user_role[]", False, "", "replica of identity roles")])
table("profile_crops", "SVC-03", "Crop grown", "Crops a farmer grows", [
    ("user_id", "uuid", False, "PK FK:profiles", ""), ("crop_code", "varchar(30)", False, "PK FK:crops", "")], mutable=False)
table("expert_expertise", "SVC-03", "Expertise", "Crops an expert advises on", [
    ("user_id", "uuid", False, "PK FK:profiles", ""), ("crop_code", "varchar(30)", False, "PK FK:crops", "")], mutable=False)

# ======================= SVC-04 assistant (agn_assistant)
table("sessions", "SVC-04", "Assistant session", "A dialogue between a user and the assistant", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, U, ""), ("language", "enum language", False, "", ""),
    ("title", "varchar(120)", True, "", "first question"), ("last_active_at", "timestamptz", False, "", "retention 180 days, BR-AST-004")])
table("turns", "SVC-04", "Turn", "One question and its answer", [
    ("id", "uuid", False, "PK", ""), ("session_id", "uuid", False, "FK:sessions", ""), ("seq", "int", False, "", ""),
    ("input_mode", "enum input_mode", False, "", ""), ("question_text", "text", False, "", ""), ("question_language", "enum language", False, "", ""),
    ("audio_media_id", "uuid", True, "REF:SVC-15.media_objects", ""), ("transcript_confidence", "real", True, "", "BR-VOX-002"),
    ("answer_text", "text", True, "", ""), ("outcome", "enum turn_outcome", False, "", ""), ("model_version", "varchar(60)", True, "", ""),
    ("index_version_id", "uuid", True, "REF:SVC-05.index_versions", ""), ("latency_ms", "int", True, "", "")], mutable=False,
    extra=["UNIQUE (session_id, seq)"])
table("citations", "SVC-04", "Citation", "Source cited by a turn", [
    ("turn_id", "uuid", False, "PK FK:turns", ""), ("idx", "smallint", False, "PK", "≤ 5, BR-AST-002"),
    ("document_id", "uuid", False, "REF:SVC-05.documents", ""), ("chunk_id", "uuid", False, "REF:SVC-05.chunks", ""),
    ("title", "text", False, "", "snapshot"), ("publisher", "text", False, "", ""), ("section", "text", True, "", "")], mutable=False)
table("ratings", "SVC-04", "Rating", "User feedback on a turn", [
    ("turn_id", "uuid", False, "PK FK:turns", ""), ("user_id", "uuid", False, U, ""), ("helpful", "boolean", False, "", ""),
    ("reason", "text", True, "", "")])
table("tool_calls", "SVC-04", "Tool call", "Platform data fetched for a turn", [
    ("id", "uuid", False, "PK", ""), ("turn_id", "uuid", False, "FK:turns", ""), ("tool", "varchar(40)", False, "", "GetLatestPrice, ListDiagnoses"),
    ("arguments", "jsonb", False, "", ""), ("result", "jsonb", True, "", ""), ("status", "varchar(20)", False, "", ""), ("latency_ms", "int", True, "", "")], mutable=False)
table("expert_corrections", "SVC-04", "Expert correction", "Correction proposed by an expert for a low-rated turn", [
    ("id", "uuid", False, "PK", ""), ("turn_id", "uuid", False, "FK:turns", ""), ("expert_id", "uuid", False, U, ""),
    ("note", "text", False, "", ""), ("source_references", "text", True, "", ""), ("status", "enum correction_status", False, "", ""),
    ("document_id", "uuid", True, "REF:SVC-05.documents", "after approval")])

# ======================= SVC-05 knowledge (agn_knowledge)
table("index_versions", "SVC-05", "Index version", "A build of the search index with its models", [
    ("id", "uuid", False, "PK", ""), ("embedding_model", "varchar(80)", False, "", "MDL-02 revision"), ("embedding_dim", "smallint", False, "", ""),
    ("reranker_model", "varchar(80)", False, "", "MDL-03"), ("status", "enum index_version_status", False, "", ""), ("activated_at", "timestamptz", True, "", "")])
table("documents", "SVC-05", "Corpus document", "Verified source document", [
    ("id", "uuid", False, "PK", ""), ("title", "text", False, "", ""), ("publisher", "text", False, "", "approved list, BR-AST-005"),
    ("source_url", "text", True, "", ""), ("language", "enum language", False, "", ""), ("crop_codes", "varchar(30)[]", False, "REF:SVC-03.crops", ""),
    ("disease_codes", "varchar(60)[]", False, "REF:SVC-08.disease_classes", "guidance for M2"), ("publication_date", "date", False, "", ""),
    ("licence", "text", False, "", ""), ("media_id", "uuid", False, "REF:SVC-15.media_objects", ""), ("status", "enum knowledge_document", False, "", "ST-07"),
    ("needs_review", "boolean", False, "", "older than 10 years"), ("error", "text", True, "", ""), ("retired_at", "timestamptz", True, "", "")])
table("chunks", "SVC-05", "Chunk", "Searchable passage of a document in one index version", [
    ("id", "uuid", False, "PK", ""), ("document_id", "uuid", False, "FK:documents", ""), ("index_version_id", "uuid", False, "FK:index_versions", ""),
    ("seq", "int", False, "", ""), ("section", "text", True, "", ""), ("language", "enum language", False, "", ""), ("text", "text", False, "", ""),
    ("tsv", "tsvector", False, "", "BM25-style lexical search"), ("embedding", "vector(1024)", False, "", "dimension fixed in AGN-DOC-14"),
    ("token_count", "int", False, "", "")], mutable=False)

# ======================= SVC-08 disease (agn_disease)
table("disease_classes", "SVC-08", "Disease class", "The 22 supported classes (reference data)", [
    ("code", "varchar(60)", False, "PK", "e.g. tomato.late_blight"), ("crop_code", "varchar(30)", False, "REF:SVC-03.crops", ""),
    ("names", "jsonb", False, "", "per language"), ("is_healthy", "boolean", False, "", "")])
table("model_versions", "SVC-08", "Model version", "Registered versions of leaf-classifier", [
    ("id", "uuid", False, "PK", ""), ("model_name", "varchar(40)", False, "", "leaf-classifier"), ("version", "varchar(20)", False, "", "semver"),
    ("status", "enum disease_model_version", False, "", "ST-06"), ("mlflow_run_id", "varchar(40)", False, "", ""),
    ("metrics", "jsonb", False, "", "macro_f1, field_f1, ece, p95_ms"), ("thresholds", "jsonb", False, "", "BR-DIS-003 values"),
    ("licence", "text", False, "", ""), ("checksum", "varchar(64)", False, "", "SHA-256"), ("promoted_at", "timestamptz", True, "", ""),
    ("promoted_by", "uuid", True, U, "")], extra=["UNIQUE (model_name, version)", "UNIQUE (model_name) WHERE status = 'ACTIVE'"])
table("diagnoses", "SVC-08", "Diagnosis", "One diagnosis request and its outcome", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, U, ""), ("media_id", "uuid", False, "REF:SVC-15.media_objects", ""),
    ("crop_hint", "varchar(30)", True, "REF:SVC-03.crops", ""), ("status", "enum diagnosis", False, "", "ST-05"),
    ("top_class_code", "varchar(60)", True, "FK:disease_classes", ""), ("top_probability", "real", True, "", ""),
    ("model_version_id", "uuid", True, "FK:model_versions", ""), ("quality", "jsonb", True, "", "resolution, laplacian, brightness"),
    ("rejection_reason", "varchar(30)", True, "", "TOO_SMALL, BLURRED, …, NOT_A_LEAF"), ("processed_at", "timestamptz", True, "", "")])
table("predictions", "SVC-08", "Prediction", "Top-3 classes of a diagnosis", [
    ("diagnosis_id", "uuid", False, "PK FK:diagnoses", ""), ("rank", "smallint", False, "PK", "1–3"),
    ("class_code", "varchar(60)", False, "FK:disease_classes", ""), ("probability", "real", False, "", "calibrated")], mutable=False)
table("labels", "SVC-08", "Label", "Confirmation or correction of a diagnosis", [
    ("id", "uuid", False, "PK", ""), ("diagnosis_id", "uuid", False, "FK:diagnoses", ""), ("labeller_id", "uuid", False, U, ""),
    ("labeller_role", "enum labeller_role", False, "", ""), ("class_code", "varchar(60)", False, "FK:disease_classes", ""), ("note", "text", True, "", "")], mutable=False)
table("training_consents", "SVC-08", "Training consent", "Opt-in for training use (BR-DIS-004)", [
    ("user_id", "uuid", False, "PK " + U, ""), ("consented", "boolean", False, "", "default false")])

# ======================= SVC-09 market-data (agn_market_data)
table("commodities", "SVC-09", "Commodity", "In-scope AGMARKNET commodities", [
    ("id", "int", False, "PK", "AGMARKNET commodity id"), ("crop_code", "varchar(30)", False, "REF:SVC-03.crops", ""), ("name", "varchar(60)", False, "", "AGMARKNET name")])
table("markets", "SVC-09", "Market", "Mandis known to the platform", [
    ("id", "int", False, "PK", "AGMARKNET market id"), ("code", "varchar(40)", False, "UQ", "e.g. KA-hubballi"), ("name", "varchar(80)", False, "", ""),
    ("district_code", "varchar(8)", True, "REF:SVC-03.districts", ""), ("location", "geography(Point,4326)", True, "", ""),
    ("in_scope", "boolean", False, "", "selection rule AGN-DOC-02 §4.4"), ("completeness", "numeric(5,4)", True, "", "")])
table("market_holidays", "SVC-09", "Market holiday", "Non-trading days per market (BR-MKT-003)", [
    ("market_id", "int", False, "PK FK:markets", ""), ("holiday_date", "date", False, "PK", "")], mutable=False)
table("ingestion_runs", "SVC-09", "Ingestion run", "A daily, backfill or replay run", [
    ("id", "uuid", False, "PK", ""), ("kind", "enum ingestion_kind", False, "", ""), ("source", "enum data_source", False, "", ""),
    ("status", "enum ingestion_run", False, "", "ST-08"), ("range_from", "date", False, "", ""), ("range_to", "date", False, "", ""),
    ("records_in", "int", False, "", ""), ("upserted", "int", False, "", ""), ("unchanged", "int", False, "", ""), ("quarantined", "int", False, "", ""),
    ("requested_by", "uuid", True, U, "replays"), ("started_at", "timestamptz", True, "", ""), ("finished_at", "timestamptz", True, "", ""), ("error", "text", True, "", "")])
table("raw_payloads", "SVC-09", "Raw payload", "Archived source response", [
    ("id", "uuid", False, "PK", ""), ("run_id", "uuid", False, "FK:ingestion_runs", ""), ("request", "jsonb", False, "", ""),
    ("response_gz", "bytea", False, "", "gzip"), ("fetched_at", "timestamptz", False, "", "")], mutable=False, append_only=True)
table("price_observations", "SVC-09", "Price observation", "Daily price and arrivals for one market, commodity, variety and grade", [
    ("id", "bigint", False, "PK", "identity"), ("trade_date", "date", False, "", "partition key"), ("market_id", "int", False, "FK:markets", ""),
    ("commodity_id", "int", False, "FK:commodities", ""), ("variety", "varchar(60)", False, "", ""), ("grade", "varchar(30)", False, "", ""),
    ("min_price", "numeric(10,2)", False, "", "INR/quintal"), ("max_price", "numeric(10,2)", False, "", ""), ("modal_price", "numeric(10,2)", False, "", ""),
    ("arrivals_tonnes", "numeric(12,3)", True, "", ""), ("revision", "smallint", False, "", "BR-MKT-002"), ("source", "enum data_source", False, "", ""),
    ("run_id", "uuid", False, "FK:ingestion_runs", "")],
    extra=["UNIQUE (trade_date, market_id, commodity_id, variety, grade)", "CHECK (min_price <= modal_price AND modal_price <= max_price)"])
table("price_observation_revisions", "SVC-09", "Price revision", "Previous values when the source changes a record", [
    ("observation_id", "bigint", False, "PK FK:price_observations", ""), ("trade_date", "date", False, "", "part of FK to partitioned parent"), ("revision", "smallint", False, "PK", ""),
    ("previous_values", "jsonb", False, "", "min, max, modal, arrivals"), ("replaced_at", "timestamptz", False, "", ""), ("run_id", "uuid", False, "FK:ingestion_runs", "")], mutable=False, append_only=True,
    extra=["FOREIGN KEY (observation_id, trade_date) REFERENCES price_observations (id, trade_date)"])
table("quarantine", "SVC-09", "Quarantined record", "Record that failed validation (BR-MKT-001)", [
    ("id", "uuid", False, "PK", ""), ("run_id", "uuid", False, "FK:ingestion_runs", ""), ("raw", "jsonb", False, "", ""),
    ("failed_check", "varchar(40)", False, "", ""), ("resolved_at", "timestamptz", True, "", "")])
table("series", "SVC-09", "Series", "A price or arrival time series", [
    ("id", "varchar(80)", False, "PK", "<crop_code>:<market_code>:<measure>"), ("commodity_id", "int", False, "FK:commodities", ""),
    ("market_id", "int", False, "FK:markets", ""), ("measure", "enum series_measure", False, "", ""), ("first_date", "date", True, "", ""),
    ("last_date", "date", True, "", ""), ("is_stale", "boolean", False, "", "BR-MKT-003")])
table("alerts", "SVC-09", "Price alert", "User threshold on a price series", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, U, ""), ("series_id", "varchar(80)", False, "FK:series", "MODAL series only"),
    ("direction", "enum alert_direction", False, "", ""), ("threshold", "numeric(10,2)", False, "", ""), ("status", "enum price_alert", False, "", "ST-09"),
    ("last_price", "numeric(10,2)", True, "", ""), ("triggered_at", "timestamptz", True, "", ""), ("expires_at", "timestamptz", False, "", "90 days")])
table("forecasts_read", "SVC-09", "Forecast (read model)", "Current forecast copied from forecast.forecast.published.v1", [
    ("series_id", "varchar(80)", False, "PK FK:series", ""), ("granularity", "enum granularity", False, "PK", ""), ("model", "varchar(40)", False, "", ""),
    ("model_version", "varchar(40)", False, "", ""), ("trained_at", "timestamptz", False, "", ""), ("mase", "real", False, "", ""),
    ("baseline", "boolean", False, "", ""), ("horizon", "jsonb", False, "", "period, mean, lo80, hi80, lo95, hi95"), ("source_event_id", "uuid", False, "", "")])

# ======================= SVC-10 forecasting (agn_forecasting)
table("series_registry", "SVC-10", "Forecast series", "Series known to forecasting with their classification", [
    ("series_id", "varchar(80)", False, "PK REF:SVC-09.series", "or demand:<district>:<category>"), ("kind", "enum forecast_kind", False, "", ""),
    ("classification", "enum series_class", False, "", "BR-MKT-006"), ("history_weeks", "int", False, "", ""), ("classified_at", "timestamptz", False, "", "")])
table("training_runs", "SVC-10", "Training run", "A scheduled, drift or manual training run", [
    ("id", "uuid", False, "PK", ""), ("trigger", "enum training_trigger", False, "", ""), ("status", "enum training_run", False, "", ""),
    ("series_count", "int", False, "", ""), ("started_at", "timestamptz", True, "", ""), ("finished_at", "timestamptz", True, "", ""), ("error", "text", True, "", "")])
table("backtests", "SVC-10", "Backtest", "Rolling-origin backtest of one model on one series", [
    ("id", "uuid", False, "PK", ""), ("run_id", "uuid", False, "FK:training_runs", ""), ("series_id", "varchar(80)", False, "FK:series_registry", ""),
    ("granularity", "enum granularity", False, "", ""), ("model", "varchar(40)", False, "", ""), ("folds", "smallint", False, "", "≥ 8"),
    ("mase", "real", True, "", ""), ("mape", "real", True, "", ""), ("coverage80", "real", True, "", ""), ("error", "text", True, "", "")], mutable=False)
table("model_selections", "SVC-10", "Model selection", "Chosen model per series and granularity in a run", [
    ("id", "uuid", False, "PK", ""), ("run_id", "uuid", False, "FK:training_runs", ""), ("series_id", "varchar(80)", False, "FK:series_registry", ""),
    ("granularity", "enum granularity", False, "", ""), ("chosen_model", "varchar(40)", False, "", ""), ("mase", "real", False, "", ""),
    ("baseline", "boolean", False, "", "BR-MKT-005"), ("report", "jsonb", False, "", "")], mutable=False)
table("forecasts", "SVC-10", "Forecast", "Published forecast for a series", [
    ("id", "uuid", False, "PK", ""), ("series_id", "varchar(80)", False, "FK:series_registry", ""), ("granularity", "enum granularity", False, "", ""),
    ("selection_id", "uuid", False, "FK:model_selections", ""), ("status", "enum forecast", False, "", "ST-10"), ("model_version", "varchar(40)", False, "", ""),
    ("mlflow_run_id", "varchar(40)", False, "", ""), ("horizon", "jsonb", False, "", ""), ("is_current", "boolean", False, "", ""), ("published_at", "timestamptz", True, "", "")],
    extra=["UNIQUE (series_id, granularity) WHERE is_current"])
table("demand_signals", "SVC-10", "Demand signal", "Weekly dealer-inquiry counts per district and category", [
    ("district_code", "varchar(8)", False, "PK REF:SVC-03.districts", ""), ("category", "enum dealer_category", False, "PK", ""),
    ("week_start", "date", False, "PK", ""), ("inquiry_count", "int", False, "", "")])

# ======================= SVC-11 community (agn_community)
table("posts", "SVC-11", "Post", "Community question or discussion", [
    ("id", "uuid", False, "PK", ""), ("author_id", "uuid", False, U, ""), ("title", "varchar(150)", False, "", "BR-COM-001"),
    ("body", "text", False, "", "≤ 5,000"), ("language", "enum language", False, "", ""), ("crop_codes", "varchar(30)[]", False, "REF:SVC-03.crops", "1–5"),
    ("district_code", "varchar(8)", True, "REF:SVC-03.districts", ""), ("image_media_ids", "uuid[]", False, "REF:SVC-15.media_objects", "≤ 4"),
    ("status", "enum community_content", False, "", "ST-11"), ("score", "int", False, "", ""), ("comment_count", "int", False, "", ""),
    ("verified_count", "smallint", False, "", "≤ 3, BR-COM-004"), ("tsv", "tsvector", False, "", ""), ("edited_at", "timestamptz", True, "", "")])
table("comments", "SVC-11", "Comment", "Comment or reply on a post", [
    ("id", "uuid", False, "PK", ""), ("post_id", "uuid", False, "FK:posts", ""), ("parent_id", "uuid", True, "FK:comments", "one level"),
    ("author_id", "uuid", False, U, ""), ("body", "text", False, "", "≤ 2,000"), ("status", "enum community_content", False, "", ""),
    ("score", "int", False, "", ""), ("verified_by", "uuid", True, U, ""), ("verified_at", "timestamptz", True, "", ""), ("edited_at", "timestamptz", True, "", "")])
table("votes", "SVC-11", "Vote", "One user's vote on a post or comment", [
    ("user_id", "uuid", False, "PK " + U, ""), ("target_type", "enum vote_target", False, "PK", ""), ("target_id", "uuid", False, "PK", ""),
    ("value", "smallint", False, "", "+1 or −1")], extra=["CHECK (value IN (-1, 1))"])
table("reports", "SVC-11", "Report", "User report on content, a message or a dealer", [
    ("id", "uuid", False, "PK", ""), ("reporter_id", "uuid", False, U, ""), ("target_type", "enum report_target", False, "", ""),
    ("target_id", "uuid", False, "", ""), ("reason", "varchar(40)", False, "", ""), ("note", "text", True, "", ""), ("status", "enum report_status", False, "", "")],
    extra=["UNIQUE (reporter_id, target_type, target_id)"])
table("moderation_actions", "SVC-11", "Moderation action", "Moderator decision and sanction", [
    ("id", "uuid", False, "PK", ""), ("moderator_id", "uuid", False, U, ""), ("target_type", "enum report_target", False, "", ""),
    ("target_id", "uuid", False, "", ""), ("author_id", "uuid", False, U, "sanction ladder per author"),
    ("action", "enum moderation_action", False, "", "BR-COM-006"), ("reason", "text", False, "", "")], mutable=False, append_only=True)
table("post_translations", "SVC-11", "Post translation", "Cached translation of a post", [
    ("post_id", "uuid", False, "PK FK:posts", ""), ("language", "enum language", False, "PK", ""), ("title", "text", False, "", ""),
    ("body", "text", False, "", ""), ("model_version", "varchar(40)", False, "", "")])
table("blocked_terms", "SVC-11", "Blocked term", "Terms that hold a post for moderation", [
    ("id", "uuid", False, "PK", ""), ("term", "varchar(80)", False, "", ""), ("language", "enum language", False, "", ""), ("created_by", "uuid", False, U, "")])

# ======================= SVC-12 dealer (agn_dealer)
table("dealers", "SVC-12", "Dealer", "Dealer shop listing", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, "UQ " + U, ""), ("shop_name", "varchar(120)", False, "", ""),
    ("address", "text", False, "", ""), ("district_code", "varchar(8)", False, "FK:district_centroids", ""), ("location", "geography(Point,4326)", False, "", "GiST index"),
    ("opening_hours", "jsonb", True, "", ""), ("photo_media_ids", "uuid[]", False, "REF:SVC-15.media_objects", ""), ("licence_numbers", "jsonb", False, "", ""),
    ("verification_expires_at", "date", True, "", "BR-DLR-004"), ("rating_sum", "int", False, "", ""), ("rating_count", "int", False, "", ""),
    ("bayes_rating", "numeric(3,2)", False, "", "BR-DLR-002"), ("status", "enum dealer_status", False, "", "")])
table("dealer_categories", "SVC-12", "Dealer category", "Categories a dealer sells", [
    ("dealer_id", "uuid", False, "PK FK:dealers", ""), ("category", "enum dealer_category", False, "PK", "")], mutable=False)
table("reviews", "SVC-12", "Review", "Farmer review of a dealer", [
    ("id", "uuid", False, "PK", ""), ("dealer_id", "uuid", False, "FK:dealers", ""), ("farmer_id", "uuid", False, U, ""),
    ("rating", "smallint", False, "", "1–5"), ("text", "varchar(1000)", True, "", ""), ("edited_at", "timestamptz", True, "", "")],
    extra=["UNIQUE (dealer_id, farmer_id)", "CHECK (rating BETWEEN 1 AND 5)"])
table("review_replies", "SVC-12", "Review reply", "Dealer's public reply", [
    ("review_id", "uuid", False, "PK FK:reviews", ""), ("text", "varchar(1000)", False, "", "")])
table("inquiries", "SVC-12", "Inquiry", "Farmer contacting a dealer from a listing", [
    ("id", "uuid", False, "PK", ""), ("dealer_id", "uuid", False, "FK:dealers", ""), ("farmer_id", "uuid", False, U, ""),
    ("category", "enum dealer_category", False, "", ""), ("district_code", "varchar(8)", False, "", "")], mutable=False)
table("district_centroids", "SVC-12", "District centroid", "Replica of profile districts for search origin", [
    ("district_code", "varchar(8)", False, "PK REF:SVC-03.districts", ""), ("centroid", "geography(Point,4326)", False, "", "")])

# ======================= SVC-13 messaging (agn_messaging)
table("conversations", "SVC-13", "Conversation", "Direct or group conversation", [
    ("id", "uuid", False, "PK", ""), ("kind", "enum conversation_kind", False, "", ""), ("direct_key", "varchar(80)", True, "UQ", "sorted user pair"),
    ("title", "varchar(80)", True, "", "groups"), ("created_by", "uuid", False, U, ""), ("context", "jsonb", True, "", "dealer card, diagnosis origin"),
    ("last_seq", "bigint", False, "", ""), ("last_message_at", "timestamptz", True, "", "")])
table("participants", "SVC-13", "Participant", "Membership and receipt watermarks", [
    ("conversation_id", "uuid", False, "PK FK:conversations", ""), ("user_id", "uuid", False, "PK " + U, ""),
    ("role", "enum participant_role", False, "", ""), ("last_delivered_seq", "bigint", False, "", "receipts ST-03"),
    ("last_read_seq", "bigint", False, "", "receipts ST-03"), ("joined_at", "timestamptz", False, "", ""), ("left_at", "timestamptz", True, "", "")])
table("messages", "SVC-13", "Message", "A message in a conversation", [
    ("id", "uuid", False, "PK", ""), ("conversation_id", "uuid", False, "FK:conversations", ""), ("seq", "bigint", False, "", "strictly increasing; gaps allowed"),
    ("sender_id", "uuid", False, U, ""), ("client_message_id", "uuid", False, "", "idempotency"), ("type", "enum message_type", False, "", ""),
    ("text", "varchar(4000)", True, "", ""), ("media_id", "uuid", True, "REF:SVC-15.media_objects", ""), ("card", "jsonb", True, "", "diagnosis or dealer card"),
    ("status", "enum message", False, "", "ST-04"), ("transcript", "text", True, "", "voice notes"), ("transcript_language", "enum language", True, "", ""),
    ("sent_at", "timestamptz", False, "", ""), ("edited_at", "timestamptz", True, "", "")],
    extra=["UNIQUE (conversation_id, seq)", "UNIQUE (conversation_id, sender_id, client_message_id)"])
table("message_edits", "SVC-13", "Message edit", "Edit history kept 90 days (BR-MSG-003)", [
    ("id", "uuid", False, "PK", ""), ("message_id", "uuid", False, "FK:messages", ""), ("previous_text", "text", False, "", ""),
    ("edited_at", "timestamptz", False, "", "")], mutable=False, append_only=True)
table("blocks", "SVC-13", "Block", "User blocks another user (BR-MSG-006)", [
    ("blocker_id", "uuid", False, "PK " + U, ""), ("blocked_id", "uuid", False, "PK " + U, "")], mutable=False)

# ======================= SVC-14 notification (agn_notification)
table("notifications", "SVC-14", "Notification", "In-app notification", [
    ("id", "uuid", False, "PK", ""), ("user_id", "uuid", False, U, ""), ("type", "enum notification_type", False, "", ""),
    ("title", "varchar(120)", False, "", "localised"), ("body", "varchar(400)", False, "", ""), ("link", "varchar(200)", False, "", ""),
    ("collapse_key", "varchar(80)", True, "", "conversation id for messages"), ("count", "int", False, "", "collapsed count"),
    ("source_event_id", "uuid", False, "", "BR-MSG-007"), ("read_at", "timestamptz", True, "", "")],
    extra=["UNIQUE (user_id, collapse_key) WHERE read_at IS NULL AND collapse_key IS NOT NULL", "UNIQUE (user_id, source_event_id)"])
table("notification_preferences", "SVC-14", "Notification preference", "Per-type opt-out", [
    ("user_id", "uuid", False, "PK " + U, ""), ("type", "enum notification_type", False, "PK", "MODERATION, SECURITY always on"), ("enabled", "boolean", False, "", "")])

# ======================= SVC-15 media (agn_media)
table("upload_sessions", "SVC-15", "Upload session", "Two-step upload in progress", [
    ("id", "uuid", False, "PK", ""), ("owner_id", "uuid", False, U, ""), ("purpose", "enum media_purpose", False, "", ""),
    ("content_type", "varchar(60)", False, "", ""), ("declared_size", "bigint", False, "", ""), ("object_key", "varchar(200)", False, "UQ", ""),
    ("status", "enum upload_status", False, "", ""), ("expires_at", "timestamptz", False, "", "")])
table("media_objects", "SVC-15", "Media object", "Stored file with ownership and metadata", [
    ("id", "uuid", False, "PK", ""), ("owner_id", "uuid", False, U, ""), ("purpose", "enum media_purpose", False, "", ""),
    ("upload_id", "uuid", False, "FK:upload_sessions", ""), ("bucket", "varchar(40)", False, "", "BUCKETS"), ("object_key", "varchar(200)", False, "UQ", ""),
    ("content_type", "varchar(60)", False, "", ""), ("size_bytes", "bigint", False, "", ""), ("sha256", "varchar(64)", False, "", ""),
    ("width", "int", True, "", ""), ("height", "int", True, "", ""), ("duration_s", "real", True, "", ""), ("deleted_at", "timestamptz", True, "", "")])

# ---------------------------------------------------------------- user_directory replicas (ADR-015)
for svc, extra_cols in (("SVC-11", []), ("SVC-12", []), ("SVC-13", [("district_code", "varchar(8)", True, "", ""), ("expertise_crop_codes", "varchar(30)[]", False, "", "BR-MSG-008")]),
                        ("SVC-14", [])):
    pass  # defined below with service-qualified names

USER_DIRECTORY_COLS = [("user_id", "uuid", False, "PK " + U, ""), ("roles", "enum user_role[]", False, "", ""),
                       ("status", "enum account", False, "", ""), ("language", "enum language", False, "", ""),
                       ("district_code", "varchar(8)", True, "", ""), ("expertise_crop_codes", "varchar(30)[]", False, "", "messaging only, BR-MSG-008"),
                       ("median_first_reply_s", "int", True, "", "messaging only, nightly from Q-MSG-013"),
                       ("identity_version", "int", False, "", "users.row_version of the last applied identity event (AGN-DOC-18)"),
                       ("profile_version", "int", False, "", "profiles.row_version of the last applied profile event"),
                       ("source_event_time", "timestamptz", False, "", "time the last event was applied (informational)")]
IDENTITY = {("price_observations", "id"), ("outbox_events", "seq")}
REPLICA_HOLDERS = ["SVC-11", "SVC-12", "SVC-13", "SVC-14"]

# ---------------------------------------------------------------- standard tables in every service database (ADR-005)
STANDARD = {
    "outbox_events": [("id", "uuid", False, "PK", "CloudEvents id"), ("seq", "bigint", False, "", "identity, assigned at insert; relay order (AGN-DOC-18)"), ("event_type", "varchar(80)", False, "", ""), ("partition_key", "varchar(80)", False, "", ""),
                      ("payload", "jsonb", False, "", "full envelope"), ("status", "enum outbox_record", False, "", "ST-12"),
                      ("created_at", "timestamptz", False, "", ""), ("published_at", "timestamptz", True, "", "pruned after 7 days")],
    "processed_events": [("event_id", "uuid", False, "PK", ""), ("event_type", "varchar(80)", False, "", ""), ("status", "enum consumed_event", False, "", "ST-12"),
                         ("attempts", "smallint", False, "", ""), ("last_error", "text", True, "", ""), ("processed_at", "timestamptz", True, "", "")],
}

# Services with a database (from registry SERVICES) — model-serving SVC-06/07 have none
from registry import SERVICES
DB_SERVICES = [k for k, v in SERVICES.items() if v[1]]

# Non-table stores per service, for AGN-DOC-05 cards
EXTRA_STORES = {
    "SVC-01": "None (declarative kong.yml in the repository); Redis rate-limit keys",
    "SVC-06": "None (model files from the local model store)",
    "SVC-07": "None persistent; Redis cache of translations; glossary as versioned file; TTS audio via media-service (bucket tts-cache)",
    "SVC-13": "Redis presence and pub/sub channels",
    "SVC-04": "Redis response cache",
    "SVC-09": "Redis latest-price cache",
}


def tables_of(svc):
    return [n for n, t in T.items() if t["svc"] == svc] + (["user_directory"] if svc in REPLICA_HOLDERS else [])


def owned_data_text(svc):
    name, db, *_ = SERVICES[svc]
    if not db:
        return EXTRA_STORES.get(svc, "None")
    s = f"{db}: " + ", ".join(tables_of(svc)) + "; standard: outbox_events, processed_events"
    if svc == "SVC-15":
        s += "; MinIO buckets: " + ", ".join(sorted(set(BUCKETS.values())))
    if svc in EXTRA_STORES:
        s += "; " + EXTRA_STORES[svc]
    return s


# ---------------------------------------------------------------- physical design (AGN-DOC-09)
# indexes: table -> [(name_suffix, method, columns_or_expression, where)]
INDEXES = {
    "refresh_tokens": [("user", "btree", "user_id", ""), ("family", "btree", "family_id", "")],
    "password_reset_tokens": [("user", "btree", "user_id", "")],
    "verification_applications": [("queue", "btree", "status, created_at", "status = 'PENDING'")],
    "audit_log": [("actor_time", "btree", "actor_id, occurred_at DESC", ""), ("target", "btree", "target_type, target_id", "")],
    "profiles": [("district", "btree", "district_code", ""), ("location", "gist", "location", "location IS NOT NULL")],
    "profile_crops": [("crop", "btree", "crop_code", "")],
    "expert_expertise": [("crop", "btree", "crop_code", "")],
    "sessions": [("user_recent", "btree", "user_id, last_active_at DESC", ""), ("age", "btree", "last_active_at", "")],
    "moderation_actions": [("author_recent", "btree", "author_id, created_at DESC", "")],
    "ratings": [("low", "btree", "created_at", "helpful = false")],
    "tool_calls": [("turn", "btree", "turn_id", "")],
    "expert_corrections": [("status", "btree", "status", "")],
    "documents": [("status", "btree", "status", ""), ("crops", "gin", "crop_codes", ""), ("diseases", "gin", "disease_codes", "")],
    "chunks": [("doc", "btree", "document_id", ""), ("version", "btree", "index_version_id", ""), ("tsv", "gin", "tsv", ""),
               ("embedding", "hnsw", "embedding vector_cosine_ops", "")],
    "diagnoses": [("user_recent", "btree", "user_id, created_at DESC", ""), ("pending", "btree", "status, created_at", "status IN ('QUEUED','PROCESSING')")],
    "labels": [("diagnosis", "btree", "diagnosis_id", "")],
    "markets": [("location", "gist", "location", "location IS NOT NULL"), ("scope", "btree", "in_scope", "")],
    "price_observations": [("series", "btree", "commodity_id, market_id, trade_date DESC", ""), ("run", "btree", "run_id", "")],
    "quarantine": [("run", "btree", "run_id", ""), ("open", "btree", "created_at", "resolved_at IS NULL")],
    "ingestion_runs": [("recent", "btree", "started_at DESC", "")],
    "series": [("pair", "btree", "commodity_id, market_id, measure", "")],
    "alerts": [("armed", "btree", "series_id", "status IN ('ARMED','TRIGGERED')"), ("user", "btree", "user_id", "")],
    "backtests": [("run_series", "btree", "run_id, series_id", "")],
    "model_selections": [("series", "btree", "series_id, granularity", "")],
    "posts": [("feed_new", "btree", "created_at DESC", "status = 'PUBLISHED'"), ("feed_top", "btree", "score DESC, created_at DESC", "status = 'PUBLISHED'"),
              ("district", "btree", "district_code, created_at DESC", ""), ("crops", "gin", "crop_codes", ""), ("tsv", "gin", "tsv", ""),
              ("held", "btree", "created_at", "status = 'HELD'")],
    "comments": [("post", "btree", "post_id, created_at", ""), ("parent", "btree", "parent_id", "parent_id IS NOT NULL")],
    "votes": [("target", "btree", "target_type, target_id", "")],
    "reports": [("queue", "btree", "status, created_at", "status = 'OPEN'"), ("target", "btree", "target_type, target_id", "")],
    "dealers": [("location", "gist", "location", ""), ("district", "btree", "district_code", "")],
    "dealer_categories": [("category", "btree", "category", "")],
    "reviews": [("dealer_recent", "btree", "dealer_id, created_at DESC", "")],
    "inquiries": [("dealer", "btree", "dealer_id, created_at", ""), ("demand", "btree", "district_code, category, created_at", "")],
    "conversations": [("recent", "btree", "last_message_at DESC", "")],
    "participants": [("user", "btree", "user_id", "left_at IS NULL")],
    "messages": [("sender", "btree", "sender_id, sent_at", "")],
    "message_edits": [("message", "btree", "message_id", ""), ("age", "btree", "edited_at", "")],
    "blocks": [("blocked", "btree", "blocked_id", "")],
    "notifications": [("user_recent", "btree", "user_id, created_at DESC", ""), ("unread", "btree", "user_id", "read_at IS NULL")],
    "media_objects": [("owner", "btree", "owner_id", "")],
    "upload_sessions": [("expiry", "btree", "expires_at", "status = 'STARTED'")],
    "outbox_events": [("pending", "btree", "seq", "status = 'PENDING'")],
    "processed_events": [("age", "btree", "processed_at", "")],
}

# explicit defaults (others: created_at now(); booleans false; counters 0; status = first enum value)
DEFAULTS = {
    ("user_directory", "identity_version"): "0", ("user_directory", "profile_version"): "0",
    ("notification_preferences", "enabled"): "true", ("price_observations", "revision"): "1",
    ("users", "preferred_language"): "'EN'", ("profiles", "preferred_language"): "'EN'",
    ("conversations", "last_seq"): "0", ("participants", "last_delivered_seq"): "0", ("participants", "last_read_seq"): "0",
    ("participants", "joined_at"): "now()", ("credentials", "password_changed_at"): "now()",
    ("role_assignments", "granted_at"): "now()", ("messages", "sent_at"): "now()", ("audit_log", "occurred_at"): "now()",
    ("raw_payloads", "fetched_at"): "now()", ("message_edits", "edited_at"): "now()", ("notifications", "count"): "1",
    ("dealers", "bayes_rating"): "3.50", ("processed_events", "attempts"): "0", ("outbox_events", "created_at"): "now()",
    ("price_observation_revisions", "replaced_at"): "now()", ("training_consents", "consented"): "false",
}
GENERATED = {
    ("posts", "tsv"): "to_tsvector('simple', coalesce(title,'') || ' ' || body)",
    ("chunks", "tsv"): "to_tsvector('simple', text)",
}
# partitioned tables: table -> (method, key, interval, retention)
PARTITIONS = {
    "price_observations": ("RANGE", "trade_date", "1 year", "Kept indefinitely (training history)"),
    "audit_log": ("RANGE", "occurred_at", "1 month", "13 monthly partitions; older detached and dropped (BR-PLT-002: 1 year)"),
    "raw_payloads": ("RANGE", "fetched_at", "1 month", "24 months; replay beyond that uses the public archive"),
}
# retention / purge jobs run by each service's scheduler (ADR-013)
RETENTION = [
    ("refresh_tokens", "Delete rows 30 days after expires_at", "BR-IDN-003"),
    ("password_reset_tokens", "Delete rows 1 day after expires_at", "BR-IDN-004"),
    ("audit_log", "Drop partitions older than 13 months", "BR-PLT-002"),
    ("sessions", "Delete sessions (and turns, citations, ratings, tool_calls by cascade) 180 days after last_active_at", "BR-AST-004"),
    ("raw_payloads", "Drop partitions older than 24 months", "AGN-DOC-09"),
    ("quarantine", "Delete resolved rows after 90 days", "AGN-DOC-09"),
    ("message_edits", "Delete rows older than 90 days", "BR-MSG-003"),
    ("notifications", "Delete rows older than 90 days", "BR-MSG-007"),
    ("upload_sessions", "Mark EXPIRED and delete objects 1 day after expires_at", "AGN-DOC-09"),
    ("outbox_events", "Delete PUBLISHED rows after 7 days", "ADR-005"),
    ("processed_events", "Delete rows older than 30 days (beyond Kafka retention)", "ADR-005"),
    ("diagnoses", "Kept until the user deletes them or the account (no age-based purge)", "BR-DIS-004"),
]
APPEND_ONLY_GRANT = "INSERT, SELECT"

# ---------------------------------------------------------------- validation
def _validate():
    import re
    for n, t in T.items():
        assert t["svc"] in DB_SERVICES, n
        names = [c[0] for c in t["cols"]]
        assert len(names) == len(set(names)), n
        assert any("PK" in c[3].split() for c in t["cols"]), f"{n} has no PK"
        for c in t["cols"]:
            for part in c[3].split():
                if part.startswith("FK:"):
                    tgt = part[3:]
                    assert tgt in T, f"{n}.{c[0]} -> {tgt}"
                    assert T[tgt]["svc"] == t["svc"], f"FK crosses service: {n}.{c[0]}"
                if part.startswith("REF:"):
                    s_, tt = part[4:].split(".")
                    assert tt in T and T[tt]["svc"] == s_, f"bad REF {n}.{c[0]}"
                    assert s_ != t["svc"], f"REF within service should be FK: {n}.{c[0]}"
            if c[1].startswith("enum "):
                e = c[1][5:].rstrip("[]")
                assert e in ENUMS, f"{n}.{c[0]} enum {e}"
    allcols = {n: {c[0] for c in t["cols"]} | {"created_at", "updated_at", "row_version"} for n, t in T.items()}
    allcols.update({k: {c[0] for c in v} for k, v in STANDARD.items()})
    allcols["user_directory"] = {c[0] for c in USER_DIRECTORY_COLS}
    for (tn, cn) in IDENTITY: assert cn in allcols[tn], (tn, cn)
    for tname, idxs in INDEXES.items():
        assert tname in allcols, tname
        for _, m, cols_, where in idxs:
            for col in re.findall(r"[a-z_]+", cols_.replace("DESC", "").replace("vector_cosine_ops", "")):
                assert col in allcols[tname], f"index {tname}.{col}"
            for col in re.findall(r"\b([a-z_]+)\b(?=\s*(?:=|IN|IS|<|>))", where):
                assert col in allcols[tname], f"index where {tname}.{col}"
    for (tn, cn) in list(DEFAULTS) + list(GENERATED):
        assert tn in allcols and cn in allcols[tn], (tn, cn)
    for tn, (m, key, *_r) in PARTITIONS.items():
        assert key in allcols[tn], (tn, key)
    for tn, *_r in RETENTION:
        assert tn in allcols, tn


_validate()
