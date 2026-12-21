"""Redis key catalogue and Kafka topic configuration (AGN-DOC-11). Validated against registry on import."""
from registry import SERVICES, EVENTS, BR

SHORT = {k: v[0].replace("-service", "").replace("api-gateway", "gateway").replace("market-data", "market").replace("speech-language", "speech")
         .replace("llm-inference", "llm") for k, v in SERVICES.items()}

# (pattern, owner, logical_db, type, ttl, purpose, invalidation, ref)
REDIS_KEYS = [
    ("ratelimit:* (Kong plugin format)", "SVC-01", 1, "counter", "window length", "Gateway rate limits per user and per IP", "Expiry", "BR-PLT-001"),
    ("agn:identity:lockout:ip:<ip>", "SVC-02", 1, "counter", "15 min", "Failed logins per IP (20 / 15 min)", "Expiry", "BR-IDN-006"),
    ("agn:identity:reset:<user_id>", "SVC-02", 1, "counter", "1 h", "Password-reset requests per account (3 / h)", "Expiry", "BR-IDN-004"),
    ("agn:identity:revoked:<user|sid>:<id>", "SVC-02", 1, "string", "15 min (access-token lifetime)", "Access tokens of a suspended or deleted user, or of a logged-out session, rejected by the gateway before they expire (AGN-DOC-20)", "Expiry", "FR-IDN-009"),
    ("agn:<service>:idem:<user_id>:<key>", "all", 1, "hash", "24 h", "Idempotency-Key: request hash and stored response", "Expiry", "AGN-DOC-06 §3"),
    ("agn:<service>:lock:<job>", "all", 1, "string", "30 s, renewed every 10 s", "Scheduler leader lock; value = instance token", "Owner releases with compare-and-delete", "ADR-013"),
    ("agn:<service>:sf:<cache key>", "all", 1, "string", "5 s", "Single-flight guard against cache stampede", "Expiry", "AGN-DOC-11 §3"),
    ("agn:profile:profile:<user_id>", "SVC-03", 0, "string (JSON)", "10 min ± 10%", "Profile for gRPC GetProfile", "Delete on update; profile.profile.updated.v1", "FR-IDN-004"),
    ("agn:profile:catalogue:<crops|districts>:<lang>", "SVC-03", 0, "string (JSON)", "24 h", "Reference catalogues", "Delete on seed migration", "API-03-004"),
    ("agn:assistant:rate:<user_id>:h:<yyyymmddhh>", "SVC-04", 1, "counter", "1 h", "Assistant requests per hour (30)", "Expiry", "BR-AST-006"),
    ("agn:assistant:rate:<user_id>:d:<yyyymmdd>", "SVC-04", 1, "counter", "24 h", "Assistant requests per day (200)", "Expiry", "BR-AST-006"),
    ("agn:knowledge:qemb:<index_version>:<sha256(query)>", "SVC-05", 0, "string (bytes)", "1 h", "Query embedding cache", "Version in key; old versions expire", "FR-AST-003"),
    ("agn:knowledge:search:<index_version>:<sha256(request)>", "SVC-05", 0, "string (JSON)", "10 min", "Hybrid search results", "Version in key; knowledge.document.retired.v1 bumps index_version", "Q-AST-007"),
    ("agn:speech:tr:<model>:<src>:<tgt>:<sha256(text)>", "SVC-07", 0, "string", "30 days", "Translation cache", "Model version in key", "FR-VOX-003"),
    ("agn:speech:tts:<model>:<lang>:<voice>:<sha256(text)>", "SVC-07", 0, "string (media_id)", "30 days", "Synthesised audio reference", "Model version in key", "FR-VOX-004"),
    ("agn:disease:active_model:<model_name>", "SVC-08", 0, "string", "60 s", "Active model version", "Delete on disease.model.promoted.v1", "FR-DIS-011"),
    ("agn:market:latest:<crop>:<market_code>", "SVC-09", 0, "hash", "26 h", "Latest modal, min, max, arrivals, trade date", "Overwritten on market.price.ingested.v1", "FR-MKT-005"),
    ("agn:market:forecast:<series_id>:<granularity>", "SVC-09", 0, "string (JSON)", "1 h", "Current forecast for API-09-006", "Delete on forecast.forecast.published.v1", "FR-MKT-009"),
    ("agn:community:feed:<sort>:<sha256(filters)>:p1", "SVC-11", 0, "string (JSON)", "30 s", "First feed page only", "Expiry (short)", "FR-COM-004"),
    ("agn:community:post:<post_id>", "SVC-11", 0, "string (JSON)", "5 min", "Post with first comments", "Delete on edit, comment, vote, moderation", "API-11-004"),
    ("agn:dealer:search:<geohash6>:<radius>:<category>", "SVC-12", 0, "string (JSON)", "5 min", "Radius search results", "Expiry; delete prefix on dealer update in that cell", "Q-DLR-001"),
    ("agn:messaging:presence:<user_id>", "SVC-13", 0, "string (replica id)", "60 s, refreshed every 25 s", "Online presence and owning hub replica", "Expiry on disconnect", "FR-MSG-004"),
    ("agn:messaging:rate:<user_id>:<yyyymmddhhmm>", "SVC-13", 1, "counter", "60 s", "Messages per minute (30)", "Expiry", "BR-MSG-004"),
    ("agn:notification:unread:<user_id>", "SVC-14", 0, "counter", "10 min", "Unread badge count", "Delete on create or read", "FR-MSG-015"),
]
PUBSUB = [
    ("agn:messaging:conv:<conversation_id>", "SVC-13", "Message, receipt and edit frames fanned out to every hub replica with a participant online"),
    ("agn:messaging:user:<user_id>", "SVC-13", "Notification and transcript frames for one user"),
]

# ---------------------------------------------------------------- Kafka
DEFAULT_TOPIC = dict(partitions=3, retention="7 days", cleanup="delete")
TOPIC_OVERRIDES = {
    "messaging.message.sent.v1": dict(partitions=6),
    "notification.notification.created.v1": dict(partitions=6),
    "market.price.ingested.v1": dict(partitions=6),
    "platform.audit.recorded.v1": dict(partitions=3, retention="30 days"),
    "identity.user.deleted.v1": dict(retention="30 days"),
    "identity.role.changed.v1": dict(retention="30 days"),
    "identity.user.registered.v1": dict(retention="30 days"),
    "profile.profile.updated.v1": dict(retention="30 days"),
    "market.ingestion.completed.v1": dict(partitions=1),
    "disease.model.promoted.v1": dict(partitions=1),
    "knowledge.document.added.v1": dict(partitions=1),
    "knowledge.document.indexed.v1": dict(partitions=1),
    "knowledge.document.retired.v1": dict(partitions=1),
}
DLT = dict(partitions=1, retention="14 days", cleanup="delete")
RETRY_BACKOFF = ["1 s", "5 s", "30 s"]


def topic(e):
    c = dict(DEFAULT_TOPIC); c.update(TOPIC_OVERRIDES.get(e, {})); return c


BROADCAST = {"disease.model.promoted.v1": "every disease worker replica must reload the model"}


def group(svc, event):
    producer = EVENTS[event][0]
    base = SERVICES[svc][0]
    if event in BROADCAST: return f"{base}.reload.<instance_id>"
    return f"{base}.worker" if svc == producer else f"{base}.{event.split('.')[0]}"


def _validate():
    import re
    for pat, owner, db, typ, ttl, purp, inv, ref in REDIS_KEYS:
        if pat.startswith("agn:"):
            seg = pat.split(":")[1]
            assert seg == "<service>" or seg in SHORT.values(), pat
            if owner != "all": assert SHORT[owner] == seg, (pat, owner)
        assert db in (0, 1)
        if ref.startswith("BR-"): assert ref in BR, ref
    for e in TOPIC_OVERRIDES: assert e in EVENTS, e
    assert set(DEFAULT_TOPIC) == {"partitions", "retention", "cleanup"}


_validate()
