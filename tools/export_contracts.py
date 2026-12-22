"""Generate event JSON Schemas (AGN-DOC-06 §8) and the Kafka topic catalogue (AGN-DOC-11 §8).

Usage: python tools/export_contracts.py
Writes contracts/events/<event>.json, contracts/events/envelope.json, infrastructure/kafka/topics.json and
contracts/authz_matrix.json (AGN-DOC-20 endpoint × role matrix, copied from the generator for the TS-03 tests).
Producers and consumers come from docs/reference/generator/registry.py; payload fields are transcribed from AGN-DOC-06 §8.2.
Notation in PAYLOADS: trailing '?' = optional, trailing '[]' = array, 'a|b' after ':' = enum.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs" / "reference" / "generator"))
import infra  # noqa: E402
from registry import EVENTS, SERVICES  # noqa: E402

PAYLOADS: dict[str, list[str]] = {
    "identity.user.registered.v1": ["user_id", "roles[]", "status", "language", "identity_version:int", "registered_at:ts",
                                    "display_name?"],  # RC-001
    "identity.role.changed.v1": ["user_id", "roles[]", "status", "identity_version:int", "changed_by", "reason"],
    "identity.verification.decided.v1": ["user_id", "application_id", "role", "decision:approved|rejected", "reason",
                                         "licence_expiry?:date", "categories[]?"],
    "identity.user.suspended.v1": ["user_id", "roles[]", "status", "identity_version:int", "suspended:bool",
                                   "until?:ts", "reason"],
    "identity.user.deleted.v1": ["user_id", "identity_version:int", "deleted_at:ts"],
    "profile.profile.updated.v1": ["user_id", "profile_version:int", "language", "state_code", "district_code",
                                   "crop_ids[]", "expertise_crop_ids[]"],
    "platform.audit.recorded.v1": ["actor_id", "actor_role", "action", "target_type", "target_id", "outcome",
                                   "reason?", "occurred_at:ts"],
    "knowledge.document.added.v1": ["document_id", "media_id", "language", "crop_ids[]", "publisher"],
    "knowledge.document.indexed.v1": ["document_id", "index_version:int", "chunk_count:int"],
    "knowledge.document.retired.v1": ["document_id", "index_version:int"],
    "disease.diagnosis.requested.v1": ["diagnosis_id", "user_id", "media_id", "crop_hint?"],
    "disease.diagnosis.completed.v1": ["diagnosis_id", "user_id", "outcome:diagnosed|unsure|healthy|rejected",
                                       "top_class?", "confidence?:num", "model_version"],
    "disease.model.promoted.v1": ["model_name", "version", "previous_version", "action:promote|rollback"],
    "market.price.ingested.v1": ["series_id", "commodity_id", "market_id", "run_id", "trade_dates[]", "latest:obj"],
    "market.ingestion.completed.v1": ["run_id", "source", "status", "records_in:int", "upserted:int",
                                      "unchanged:int", "quarantined:int", "started_at:ts", "finished_at:ts"],
    "market.alert.triggered.v1": ["alert_id", "user_id", "series_id", "direction", "threshold:num", "price:num",
                                  "trade_date:date"],
    "forecast.forecast.published.v1": ["series_id", "kind:price|arrival|demand", "granularity", "model",
                                       "model_version", "trained_at:ts", "mase:num", "baseline:bool", "horizon[]:obj"],
    "community.comment.created.v1": ["comment_id", "post_id", "parent_id?", "author_id", "post_author_id",
                                     "parent_author_id?"],
    "community.answer.verified.v1": ["comment_id", "post_id", "expert_id", "post_author_id", "comment_author_id"],
    "community.content.moderated.v1": ["target_type", "target_id", "author_id", "action", "sanction?",
                                       "moderator_id", "reason"],
    "dealer.inquiry.recorded.v1": ["inquiry_id", "dealer_id", "farmer_id", "category", "district_code",
                                   "occurred_at:ts"],
    "dealer.review.created.v1": ["review_id", "dealer_id", "farmer_id", "rating:int", "dealer_user_id?"],  # RC-011
    "messaging.message.sent.v1": ["message_id", "conversation_id", "seq:int", "sender_id", "type",
                                  "recipient_ids[]", "offline_recipient_ids[]", "media_id?"],
    "messaging.message.transcribed.v1": ["message_id", "conversation_id", "transcript", "language", "confidence:num"],
    "notification.notification.created.v1": ["notification_id", "user_id", "type", "title", "body", "link",
                                             "created_at:ts", "unread_count:int"],
}

TYPES = {
    "int": {"type": "integer"},
    "num": {"type": "number"},
    "bool": {"type": "boolean"},
    "ts": {"type": "string", "format": "date-time"},
    "date": {"type": "string", "format": "date"},
    "obj": {"type": "object"},
    "str": {"type": "string"},
}


def field_schema(spec: str) -> tuple[str, dict, bool]:
    name, _, typ = spec.partition(":")
    optional = name.endswith("?")
    name = name.rstrip("?")
    is_array = name.endswith("[]")
    name = name.removesuffix("[]").rstrip("?")
    if "|" in typ:
        schema: dict = {"type": "string", "enum": typ.split("|")}
    else:
        schema = dict(TYPES[typ or "str"])
    if is_array:
        schema = {"type": "array", "items": schema}
    return name, schema, optional


def event_schema(event: str) -> dict:
    props, required = {}, []
    for spec in PAYLOADS[event]:
        name, schema, optional = field_schema(spec)
        props[name] = schema
        if not optional:
            required.append(name)
    producer, key, consumers = EVENTS[event]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"contracts/events/{event}.json",
        "title": event,
        "description": f"Producer {producer}; partition key {key}; consumers {', '.join(consumers)} (AGN-DOC-06 §8.2).",
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": True,  # tolerant readers (AGN-DOC-06 §2.2)
        "x-partition-key": key,
    }


ENVELOPE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "contracts/events/envelope.json",
    "title": "CloudEvents 1.0 envelope (ADR-006)",
    "type": "object",
    "properties": {
        "specversion": {"const": "1.0"},
        "id": {"type": "string"},
        "type": {"type": "string", "pattern": r"^[a-z_]+\.[a-z_]+\.[a-z_]+\.v[0-9]+$"},
        "source": {"type": "string", "pattern": "^/services/[a-z-]+$"},
        "subject": {"type": "string"},
        "time": {"type": "string", "format": "date-time"},
        "datacontenttype": {"const": "application/json"},
        "dataschema": {"type": "string"},
        "traceparent": {"type": "string"},
        "correlationid": {"type": "string"},
        "data": {"type": "object"},
    },
    "required": ["specversion", "id", "type", "source", "subject", "time", "datacontenttype", "data"],
}


def days(retention: str) -> int:
    return int(retention.split()[0])


def topics() -> list[dict]:
    out = []
    for event, (producer, key, consumers) in EVENTS.items():
        cfg = infra.topic(event)
        out.append({
            "name": event,
            "partitions": cfg["partitions"],
            "retention_ms": days(cfg["retention"]) * 86_400_000,
            "key": key,
            "producer": producer,
            "consumer_groups": sorted({infra.group(s, event) for s in consumers}),
        })
        out.append({
            "name": f"{event}.dlt",
            "partitions": infra.DLT["partitions"],
            "retention_ms": days(infra.DLT["retention"]) * 86_400_000,
            "key": key,
            "producer": "consumers",
            "consumer_groups": [],
        })
    return out


if __name__ == "__main__":
    missing = set(EVENTS) ^ set(PAYLOADS)
    assert not missing, f"registry and PAYLOADS disagree: {missing}"
    ev_dir = ROOT / "contracts" / "events"
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / "envelope.json").write_text(json.dumps(ENVELOPE, indent=2) + "\n")
    for e in EVENTS:
        (ev_dir / f"{e}.json").write_text(json.dumps(event_schema(e), indent=2) + "\n")
    kdir = ROOT / "infrastructure" / "kafka"
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "topics.json").write_text(json.dumps(topics(), indent=2) + "\n")
    svc_dir = ROOT / "contracts" / "services.json"
    svc_dir.write_text(json.dumps(
        {k: {"name": v[0], "database": v[1], "http_port": v[2], "grpc_port": v[3]} for k, v in SERVICES.items()},
        indent=2) + "\n")
    matrix = json.loads((ROOT / "docs" / "reference" / "generator" / "authz_matrix.json").read_text())
    admin_only = {r: r == "ADMIN" for r in ("ANON", "FARMER", "EXPERT", "DEALER", "MODERATOR", "ADMIN")}
    matrix["GET /api/v1/admin/disease-models/training-export"] = admin_only  # RC-026: Q-DIS-005 retraining export
    signed_in = {r: r != "ANON" for r in admin_only}  # as GET /api/v1/markets
    for path in ("/api/v1/markets/{market}/weather", "/api/v1/markets/{market}/soil",
                 "/api/v1/commodities/{commodity}/production"):
        matrix[f"GET {path}"] = signed_in  # RC-038: weather, soil and crop statistics beside the prices
    (ROOT / "contracts" / "authz_matrix.json").write_text(json.dumps(matrix, indent=2) + "\n")
    print(f"{len(EVENTS)} event schemas, {len(topics())} topics (incl. DLTs), services.json written")
