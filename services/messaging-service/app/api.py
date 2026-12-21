"""REST endpoints API-13-001 … 012 and the WebSocket API-13-013 (AGN-DOC-06 §5.13, §6.2)."""
import asyncio
import contextlib
import json
from typing import Any, Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from fastapi import APIRouter, Depends, Query, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import MessagingService

router = APIRouter()
log = get_logger(__name__)
MessageType = Literal["text", "image", "voice", "diagnosis_share", "dealer_card"]


def svc(app) -> MessagingService:
    return app.state.messaging


class DirectIn(BaseModel):
    user_id: str
    context: dict[str, Any] | None = None


class GroupIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    participant_ids: list[str] = Field(min_length=1, max_length=60)
    admin_ids: list[str] = Field(default_factory=list, max_length=5)


class ParticipantsPatch(BaseModel):
    add: list[str] = Field(default_factory=list, max_length=60)
    remove: list[str] = Field(default_factory=list, max_length=60)
    make_admin: list[str] = Field(default_factory=list, max_length=5)
    revoke_admin: list[str] = Field(default_factory=list, max_length=5)


class SendIn(BaseModel):
    client_message_id: str
    message_type: MessageType
    text: str | None = Field(None, max_length=8000)
    media_id: str | None = None
    card: dict[str, Any] | None = None


class EditIn(BaseModel):
    text: str = Field(max_length=8000)


class ReadIn(BaseModel):
    up_to_seq: int = Field(ge=0)


@router.get("/api/v1/conversations")  # API-13-001
async def conversations(request: Request, limit: int = Query(30, ge=1, le=100), p: Principal = Depends(current_principal),
                        session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request.app).list_conversations(session, p.user_id, limit)}


@router.post("/api/v1/conversations")  # API-13-002
async def direct(body: DirectIn, request: Request, response: Response, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    conv, created = await run_tx(session, lambda: svc(request.app).get_or_create_direct(
        session, p.user_id, list(p.roles), body.user_id, body.context))
    response.status_code = 201 if created else 200
    return conv


@router.post("/api/v1/conversations/groups", status_code=201)  # API-13-003
async def group(body: GroupIn, request: Request, p: Principal = Depends(require_roles("expert", "admin")),
                session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request.app).create_group(session, p.user_id, body.title,
                                                                       body.participant_ids, body.admin_ids))


@router.patch("/api/v1/conversations/{conversation_id}/participants")  # API-13-004
async def participants(conversation_id: str, body: ParticipantsPatch, request: Request,
                       p: Principal = Depends(require_roles("expert", "admin")), session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request.app).update_participants(
        session, p.user_id, "admin" in p.roles, conversation_id, body.add, body.remove, body.make_admin,
        body.revoke_admin))


@router.get("/api/v1/conversations/{conversation_id}/messages")  # API-13-005
async def history(conversation_id: str, request: Request, before_seq: int | None = Query(None, ge=1),
                  after_seq: int | None = Query(None, ge=0), limit: int = Query(50, ge=1, le=200),
                  lang: Literal["en", "hi", "kn", "te", "ta"] | None = None, p: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    return await svc(request.app).history(session, p.user_id, conversation_id, before_seq, after_seq, limit, lang)


@router.post("/api/v1/conversations/{conversation_id}/messages", status_code=201)  # API-13-006
async def send(conversation_id: str, body: SendIn, request: Request, response: Response,
               p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    msg, created, frames = await run_tx(session, lambda: svc(request.app).send(
        session, p.user_id, list(p.roles), conversation_id, body.client_message_id, body.message_type, body.text,
        body.media_id, body.card))
    await request.app.state.hub.publish(frames)
    if not created:
        response.status_code = 200
    return msg


@router.patch("/api/v1/messages/{message_id}")  # API-13-007
async def edit(message_id: str, body: EditIn, request: Request, p: Principal = Depends(current_principal),
               session: AsyncSession = Depends(get_session)):
    msg, frames = await run_tx(session, lambda: svc(request.app).edit(session, p.user_id, message_id, body.text))
    await request.app.state.hub.publish(frames)
    return msg


@router.delete("/api/v1/messages/{message_id}", status_code=204)  # API-13-008
async def delete(message_id: str, request: Request, scope: Literal["me", "everyone"] = "me",
                 p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    frames = await run_tx(session, lambda: svc(request.app).delete(session, p.user_id, message_id, scope))
    await request.app.state.hub.publish(frames)
    return Response(status_code=204)


@router.post("/api/v1/conversations/{conversation_id}/read", status_code=204)  # API-13-009
async def read(conversation_id: str, body: ReadIn, request: Request, p: Principal = Depends(current_principal),
               session: AsyncSession = Depends(get_session)):
    frames = await run_tx(session, lambda: svc(request.app).receipt(session, p.user_id, conversation_id,
                                                                    body.up_to_seq, "read"))
    await request.app.state.hub.publish(frames)
    return Response(status_code=204)


@router.get("/api/v1/experts/suggestions")  # API-13-010
async def experts(request: Request, crop: str = Query(max_length=30), district: str | None = Query(None, max_length=8),
                  p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request.app).expert_suggestions(session, p.user_id, crop, district)}


@router.put("/api/v1/blocks/{user_id}", status_code=204)  # API-13-011
async def block(user_id: str, request: Request, p: Principal = Depends(current_principal),
                session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request.app).block(session, p.user_id, user_id, True))
    return Response(status_code=204)


@router.delete("/api/v1/blocks/{user_id}", status_code=204)  # API-13-012
async def unblock(user_id: str, request: Request, p: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request.app).block(session, p.user_id, user_id, False))
    return Response(status_code=204)


# ---------------------------------------------------------------------- WebSocket (API-13-013)
@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str | None = None):
    app = ws.app
    try:
        principal = await app.state.token_verifier.verify(token or "")
    except Exception:
        await ws.close(code=4401, reason="PLT_UNAUTHENTICATED")
        return
    await ws.accept()
    hub, user = app.state.hub, principal.user_id
    await hub.register(user, ws)
    pinger = asyncio.create_task(_ping(ws, hub, user, app.state.settings.ping_interval_s))
    try:
        while True:
            raw = await ws.receive_text()
            try:
                frame = json.loads(raw)
                await _handle(app, ws, principal, frame)
            except AgnError as exc:
                await ws.send_text(json.dumps({"type": "error", "code": exc.code, "message": exc.message,
                                               "client_message_id": (frame or {}).get("client_message_id")}))
            except (ValueError, KeyError, TypeError):
                await ws.send_text(json.dumps({"type": "error", "code": "PLT_VALIDATION_FAILED",
                                               "message": "Malformed frame."}))
    except WebSocketDisconnect:
        pass
    finally:
        pinger.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pinger
        await hub.unregister(user, ws)


async def _ping(ws: WebSocket, hub, user: str, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await ws.send_text('{"type":"ping"}')
            await hub.touch(user)
        except Exception:
            return


async def _handle(app, ws: WebSocket, principal: Principal, frame: dict[str, Any]) -> None:
    kind = frame.get("type")
    messaging: MessagingService = app.state.messaging
    user = principal.user_id
    if kind == "ping":
        await ws.send_text('{"type":"pong"}')
        await app.state.hub.touch(user)
        return
    if kind == "pong":
        await app.state.hub.touch(user)
        return
    async with app.state.sessionmaker() as session:
        if kind == "hello":
            cursors = {str(k): int(v) for k, v in (frame.get("cursors") or {}).items()}
            for f in await messaging.missed(session, user, cursors):
                await ws.send_text(json.dumps(f))
        elif kind == "send":
            msg, _created, frames = await run_tx(session, lambda: messaging.send(
                session, user, list(principal.roles), frame["conversation_id"], frame["client_message_id"],
                frame["message_type"], frame.get("text"), frame.get("media_id"), frame.get("card")))
            await ws.send_text(json.dumps({"type": "ack", "client_message_id": frame["client_message_id"],
                                           "message_id": msg["message_id"], "seq": msg["seq"],
                                           "sent_at": msg["sent_at"]}))
            await app.state.hub.publish(frames)
        elif kind in ("delivered", "read"):
            frames = await run_tx(session, lambda: messaging.receipt(session, user, frame["conversation_id"],
                                                                     int(frame["up_to_seq"]), kind))
            await app.state.hub.publish(frames)
        else:
            raise AgnError("PLT_VALIDATION_FAILED", "Unknown frame type.")
