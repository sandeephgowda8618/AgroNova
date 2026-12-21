"""CloudEvents envelope and schema validation (AGN-DOC-06 §8, ADR-006)."""
import json
import os
import pathlib
from datetime import UTC, datetime
from functools import cache
from typing import Any

import jsonschema

from agn_common.ids import new_id
from agn_common.logging import request_id_var

# In the repo: <root>/contracts/events. In images: set AGN_CONTRACTS_DIR (the Dockerfile copies contracts/ in).
CONTRACTS_DIR = pathlib.Path(
    os.environ.get("AGN_CONTRACTS_DIR") or pathlib.Path(__file__).resolve().parents[4] / "contracts" / "events")


class SchemaError(ValueError):
    """Payload does not match its event schema: a permanent error (straight to the DLT for consumers)."""


@cache
def _validator(event_type: str, contracts_dir: str) -> jsonschema.Draft202012Validator:
    path = pathlib.Path(contracts_dir) / f"{event_type}.json"
    if not path.exists():
        raise SchemaError(f"unknown event type {event_type}")
    return jsonschema.Draft202012Validator(json.loads(path.read_text()))


def validate_payload(event_type: str, data: dict[str, Any], contracts_dir: pathlib.Path = CONTRACTS_DIR) -> None:
    errors = sorted(_validator(event_type, str(contracts_dir)).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        raise SchemaError(f"{event_type}: " + "; ".join(e.message for e in errors[:5]))


def make_envelope(
    event_type: str, source_service: str, subject: str, data: dict[str, Any], *,
    traceparent: str | None = None, event_id: str | None = None, time: datetime | None = None,
) -> dict[str, Any]:
    env = {
        "specversion": "1.0",
        "id": event_id or new_id(),
        "type": event_type,
        "source": f"/services/{source_service}",
        "subject": str(subject),
        "time": (time or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
        "datacontenttype": "application/json",
        "dataschema": f"contracts/events/{event_type}.json",
        "data": data,
    }
    if traceparent:
        env["traceparent"] = traceparent
    if (rid := request_id_var.get()) is not None:
        env["correlationid"] = rid
    return env
