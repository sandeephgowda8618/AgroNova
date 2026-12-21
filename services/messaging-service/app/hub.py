"""Real-time hub (AGN-DOC-06 §6.2, AGN-DOC-11 §4.1).

Each replica keeps its own WebSocket connections. Frames are published on Redis channels
agn:messaging:conv:<conversation_id> (message, receipt, edit, transcript frames, with the recipient list) and
agn:messaging:user:<user_id> (notification frames). Every replica pattern-subscribes once and delivers to the
recipients connected to it, so a message reaches the recipient whichever replica holds their socket.
Presence is agn:messaging:presence:<user_id> = replica id, 60 s TTL refreshed with each ping.
"""
import asyncio
import contextlib
import json
from collections import defaultdict
from typing import Any

from agn_common.logging import get_logger

log = get_logger(__name__)
CONV = "agn:messaging:conv:"
USER = "agn:messaging:user:"
PRESENCE = "agn:messaging:presence:"


class Hub:
    def __init__(self, redis, replica_id: str, presence_ttl_s: int = 60) -> None:
        self.redis, self.replica_id, self.ttl = redis, replica_id, presence_ttl_s
        self.sockets: dict[str, set[Any]] = defaultdict(set)
        self._task: asyncio.Task | None = None
        self._pubsub = None
        self.ready = asyncio.Event()

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._pubsub = self.redis.pubsub()
        await self._pubsub.psubscribe(f"{CONV}*", f"{USER}*")
        self._task = asyncio.create_task(self._reader())
        self.ready.set()

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        if self._pubsub is not None:
            with contextlib.suppress(Exception):
                await self._pubsub.punsubscribe()
                await self._pubsub.aclose()

    async def _reader(self) -> None:
        while True:
            try:
                msg = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("hub_reader_error", error=repr(exc))
                await asyncio.sleep(1)
                continue
            if not msg:
                continue
            try:
                channel = msg["channel"].decode() if isinstance(msg["channel"], bytes) else msg["channel"]
                body = json.loads(msg["data"])
                targets = body["to"] if channel.startswith(CONV) else [channel[len(USER):]]
                await self._deliver(targets, body["frame"])
            except Exception as exc:
                log.warning("hub_dispatch_error", error=repr(exc))

    async def _deliver(self, user_ids: list[str], frame: dict[str, Any]) -> None:
        text = json.dumps(frame)
        for uid in user_ids:
            for ws in list(self.sockets.get(uid, ())):
                try:
                    await ws.send_text(text)
                except Exception:
                    self.sockets[uid].discard(ws)

    # ------------------------------------------------------------------ connections and presence
    async def register(self, user_id: str, ws) -> None:
        self.sockets[user_id].add(ws)
        await self.touch(user_id)

    async def unregister(self, user_id: str, ws) -> None:
        self.sockets[user_id].discard(ws)
        if not self.sockets[user_id]:
            self.sockets.pop(user_id, None)
            with contextlib.suppress(Exception):
                await self.redis.delete(f"{PRESENCE}{user_id}")

    async def touch(self, user_id: str) -> None:
        with contextlib.suppress(Exception):
            await self.redis.set(f"{PRESENCE}{user_id}", self.replica_id, ex=self.ttl)

    async def online(self, user_ids: list[str]) -> set[str]:
        if not user_ids:
            return set()
        try:
            values = await self.redis.mget([f"{PRESENCE}{u}" for u in user_ids])
        except Exception:
            return set()
        return {u for u, v in zip(user_ids, values, strict=True) if v}

    # ------------------------------------------------------------------ publishing (after commit)
    async def publish(self, frames: list[tuple[str, str, list[str], dict[str, Any]]]) -> None:
        """frames: (kind 'conv'|'user', id, recipients, frame)."""
        for kind, key, to, frame in frames:
            channel = f"{CONV}{key}" if kind == "conv" else f"{USER}{key}"
            try:
                await self.redis.publish(channel, json.dumps({"to": to, "frame": frame}, default=str))
            except Exception as exc:  # recipients still get the message on resume (hello) or history
                log.warning("hub_publish_failed", channel=channel, error=repr(exc))
