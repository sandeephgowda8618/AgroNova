"""Idempotency-Key handling for creating POSTs (AGN-DOC-06 §3, AP-06).

Same key and same body within 24 h returns the stored response; same key with a different body is
PLT_IDEMPOTENCY_MISMATCH. Stored in Redis logical DB 1 as agn:<service>:idem:<user_id>:<key>.
"""
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from agn_common.errors import AgnError

TTL_S = 24 * 3600


class IdempotencyStore:
    def __init__(self, redis, service: str) -> None:
        self.redis, self.service = redis, service

    @staticmethod
    def request_hash(body: Any) -> str:
        return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()

    async def run(self, user_id: str, key: str | None, body: Any,
                  action: Callable[[], Awaitable[tuple[int, Any]]]) -> tuple[int, Any]:
        """Execute action once per (user, key). Returns (status_code, json_body)."""
        if key is None:
            return await action()
        try:
            uuid.UUID(key)
        except ValueError as exc:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "Idempotency-Key", "reason": "NOT_UUID"}]) from exc
        rkey = f"agn:{self.service}:idem:{user_id}:{key}"
        digest = self.request_hash(body)
        # Reserve the key; a concurrent duplicate sees the reservation and gets a conflict instead of a second write.
        reserved = await self.redis.hsetnx(rkey, "hash", digest)
        if not reserved:
            stored = await self.redis.hgetall(rkey)
            stored = {k.decode() if isinstance(k, bytes) else k: v.decode() if isinstance(v, bytes) else v
                      for k, v in stored.items()}
            if stored.get("hash") != digest:
                raise AgnError("PLT_IDEMPOTENCY_MISMATCH")
            if stored.get("state") != "done":
                raise AgnError("PLT_CONFLICT", "The same request is still being processed.")
            return int(stored["status"]), json.loads(stored["body"])
        await self.redis.expire(rkey, TTL_S)
        try:
            status, result = await action()
        except Exception:
            await self.redis.delete(rkey)  # a failed attempt may be retried with the same key
            raise
        await self.redis.hset(rkey, mapping={"state": "done", "status": status, "body": json.dumps(result, default=str)})
        return status, result
