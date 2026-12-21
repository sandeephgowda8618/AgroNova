"""Cursor pagination (AGN-DOC-06 §3): ?limit=20&cursor=… → {"items": [...], "next_cursor": ... | null}."""
import base64
import json
from typing import Any, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel

from agn_common.errors import AgnError

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(values: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values, default=str).encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, json.JSONDecodeError) as exc:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc


class PageParams:
    def __init__(self, limit: int = Query(20, ge=1, le=100), cursor: str | None = Query(None)) -> None:
        self.limit = limit
        self.cursor = decode_cursor(cursor)
