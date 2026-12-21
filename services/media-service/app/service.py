"""media-service use cases: two-step uploads (AGN-DOC-06 §3), validation and re-encoding, signed URLs, deletion."""
import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from agn_common.errors import AgnError, CommittingError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import Rejected, audio_duration, reencode_image, sniff
from app.policy import AUDIO, AUDIO_MAX_S, AUDIO_MIN_S, EXTENSIONS, IMAGES, PURPOSES, Purpose
from app.settings import MediaSettings
from app.storage import ObjectStore

SERVICE = "media-service"
log = get_logger(__name__)
REASON_MESSAGES = {
    "UNSUPPORTED_TYPE": "This file type is not supported.",
    "TOO_LARGE": "The file is too large.",
    "TOO_MANY_PIXELS": "The image is too large. Use a smaller photo.",
    "UNREADABLE_IMAGE": "The image could not be read. Retake the photo.",
    "TYPE_MISMATCH": "The file does not match the declared type.",
    "AUDIO_TOO_SHORT": "The recording is too short. Speak for at least one second.",
    "AUDIO_TOO_LONG": "The recording is longer than 60 seconds.",
    "UNREADABLE_AUDIO": "The recording could not be read. Record again.",
    "NOT_UPLOADED": "The file was not received. Upload it again.",
}


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def reject(purpose: Purpose, reason: str, status: int = 422, cls: type[AgnError] = AgnError) -> AgnError:
    return cls(purpose.error_code, REASON_MESSAGES.get(reason, reason), http_status=status, rule=purpose.rule,
                    details=[{"field": "file", "reason": reason}])


class MediaService:
    def __init__(self, settings: MediaSettings, store: ObjectStore) -> None:
        self.s, self.store = settings, store

    # ------------------------------------------------------------------ API-15-001 start
    async def start_upload(self, session: AsyncSession, owner_id: str, purpose_name: str, content_type: str,
                           size: int) -> dict[str, Any]:
        purpose = PURPOSES.get(purpose_name)
        # browsers label recordings with codec parameters ("audio/webm;codecs=opus"); the media type is what the
        # policy names (BR-VOX-001 checks the codec itself when the upload is inspected)
        content_type = content_type.split(";", 1)[0].strip()
        if purpose is None or not purpose.client_upload:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "purpose", "reason": "UNSUPPORTED"}])
        if content_type not in purpose.types:
            status = 415 if purpose.types <= IMAGES else 422
            raise reject(purpose, "UNSUPPORTED_TYPE", status)
        if size > purpose.max_bytes:
            raise AgnError("PLT_PAYLOAD_TOO_LARGE", f"The file is larger than {purpose.max_bytes // (1024 * 1024)} MB.",
                           rule=purpose.rule, details=[{"field": "size", "reason": "TOO_LARGE"}])
        upload_id = uuid7()
        key = f"{owner_id}/{upload_id}"
        expires = datetime.now(UTC) + timedelta(seconds=self.s.upload_ttl_s)
        await session.execute(text(
            "INSERT INTO upload_sessions (id, owner_id, purpose, content_type, declared_size, object_key, expires_at) "
            "VALUES (:id, :o, CAST(:p AS media_purpose), :ct, :sz, :k, :exp)"),
            {"id": upload_id, "o": uuid.UUID(owner_id), "p": purpose_name.upper(), "ct": content_type, "sz": size,
             "k": key, "exp": expires})
        url = await self.store.presign_put(self.s.staging_bucket, key, self.s.upload_ttl_s, content_type)
        return {"upload_id": str(upload_id), "upload_url": url, "method": "PUT",
                "headers": {"Content-Type": content_type}, "expires_at": iso(expires)}

    # ------------------------------------------------------------------ API-15-002 complete
    async def complete_upload(self, session: AsyncSession, owner_id: str, upload_id: str) -> dict[str, Any]:
        row = (await session.execute(text(
            "SELECT * FROM upload_sessions WHERE id = :i AND owner_id = :o FOR UPDATE"),
            {"i": uuid.UUID(upload_id), "o": uuid.UUID(owner_id)})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND")
        if row.status == "COMPLETED":  # idempotent: completing twice returns the same object
            media = (await session.execute(text("SELECT * FROM media_objects WHERE upload_id = :u"),
                                           {"u": row.id})).one()
            return media_json(media)
        if row.status != "STARTED" or row.expires_at < datetime.now(UTC):
            raise AgnError("PLT_CONFLICT", "This upload has expired. Start again.")
        purpose_name = row.purpose.lower()
        purpose = PURPOSES[purpose_name]
        data = await self.store.get(self.s.staging_bucket, row.object_key, purpose.max_bytes)
        try:
            if data is None:
                raise Rejected("NOT_UPLOADED")
            inspected = self._inspect(purpose, data)
        except Rejected as exc:
            await session.execute(text("UPDATE upload_sessions SET status = 'REJECTED' WHERE id = :i"), {"i": row.id})
            await self.store.delete(self.s.staging_bucket, row.object_key)
            status = 413 if exc.reason == "TOO_LARGE" else (415 if exc.reason in ("UNSUPPORTED_TYPE", "TYPE_MISMATCH")
                                                            and purpose.types <= IMAGES else 422)
            raise reject(purpose, exc.reason, status, CommittingError) from exc  # the REJECTED status is kept
        media_id = await self._store_object(session, owner_id=uuid.UUID(owner_id), purpose_name=purpose_name,
                                            upload_id=row.id, inspected=inspected)
        await session.execute(text("UPDATE upload_sessions SET status = 'COMPLETED' WHERE id = :i"), {"i": row.id})
        await self.store.delete(self.s.staging_bucket, row.object_key)
        media = (await session.execute(text("SELECT * FROM media_objects WHERE id = :i"), {"i": media_id})).one()
        return media_json(media)

    def _inspect(self, purpose: Purpose, data: bytes):
        if len(data) > purpose.max_bytes:
            raise Rejected("TOO_LARGE")
        actual = sniff(data[:16])
        if actual is None or actual not in purpose.types:
            raise Rejected("UNSUPPORTED_TYPE")
        if actual in IMAGES:
            return reencode_image(data, actual, self.s.max_megapixels)
        from app.content import Inspected

        result = Inspected(actual, data)
        if actual in AUDIO:
            dur = audio_duration(data, actual)
            if dur is None:
                raise Rejected("UNREADABLE_AUDIO")
            if dur < AUDIO_MIN_S:
                raise Rejected("AUDIO_TOO_SHORT")
            if dur > AUDIO_MAX_S:
                raise Rejected("AUDIO_TOO_LONG")
            result.duration_s = round(dur, 2)
        return result

    async def _store_object(self, session: AsyncSession, *, owner_id: uuid.UUID, purpose_name: str,
                            upload_id: uuid.UUID, inspected) -> uuid.UUID:
        purpose = PURPOSES[purpose_name]
        media_id = uuid7()
        now = datetime.now(UTC)
        key = f"{now:%Y/%m}/{media_id}.{EXTENSIONS[inspected.content_type]}"
        await self.store.put(purpose.bucket, key, inspected.data, inspected.content_type)
        await session.execute(text(
            "INSERT INTO media_objects (id, owner_id, purpose, upload_id, bucket, object_key, content_type, size_bytes, "
            "sha256, width, height, duration_s) VALUES (:id, :o, CAST(:p AS media_purpose), :u, :b, :k, :ct, :sz, "
            ":sha, :w, :h, :d)"),
            {"id": media_id, "o": owner_id, "p": purpose_name.upper(), "u": upload_id, "b": purpose.bucket, "k": key,
             "ct": inspected.content_type, "sz": len(inspected.data),
             "sha": hashlib.sha256(inspected.data).hexdigest(), "w": inspected.width, "h": inspected.height,
             "d": inspected.duration_s})
        return media_id

    # ------------------------------------------------------------------ reads
    async def _object(self, session: AsyncSession, media_id: str):
        try:
            mid = uuid.UUID(media_id)
        except ValueError as exc:
            raise AgnError("PLT_NOT_FOUND") from exc
        row = (await session.execute(text("SELECT * FROM media_objects WHERE id = :i AND deleted_at IS NULL"),
                                     {"i": mid})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND")
        return row

    @staticmethod
    def may_read(row, user_id: str, roles: frozenset[str]) -> bool:
        """Owner always; public content (community images, dealer photos) for any signed-in user; verification
        and knowledge documents for administrators. Message media reach other participants only through
        messaging-service (GetSignedUrl), which knows the conversation (RC-004)."""
        purpose = PURPOSES[row.purpose.lower()]
        if str(row.owner_id) == user_id or purpose.shared_read:
            return True
        return "admin" in roles and row.purpose in ("VERIFICATION_DOCUMENT", "KNOWLEDGE_DOCUMENT")

    async def signed_url_for_user(self, session: AsyncSession, media_id: str, user_id: str,
                                  roles: frozenset[str]) -> str:
        row = await self._object(session, media_id)
        if not self.may_read(row, user_id, roles):
            raise AgnError("PLT_NOT_FOUND")  # AGN-DOC-20 §5.2: invisible objects are not found
        return await self._sign(row, self.s.signed_url_ttl_s)

    async def signed_url(self, session: AsyncSession, media_id: str, ttl_s: int | None) -> tuple[str, datetime]:
        row = await self._object(session, media_id)
        ttl = min(ttl_s or self.s.signed_url_ttl_s, 3600)
        return await self._sign(row, ttl), datetime.now(UTC) + timedelta(seconds=ttl)

    async def _sign(self, row, ttl: int) -> str:
        filename = row.object_key.rsplit("/", 1)[-1]
        return await self.store.presign_get(row.bucket, row.object_key, ttl, filename, row.content_type)

    async def read_bytes(self, session: AsyncSession, media_id: str) -> tuple[bytes, str]:
        row = await self._object(session, media_id)
        data = await self.store.get(row.bucket, row.object_key, row.size_bytes)
        if data is None:
            raise AgnError("PLT_NOT_FOUND")
        return data, row.content_type

    async def put_internal(self, session: AsyncSession, owner_id: str, purpose_name: str, content_type: str,
                           data: bytes) -> tuple[str, int]:
        """Media.PutObject for service-generated files such as synthesised speech (RC-004)."""
        purpose = PURPOSES.get(purpose_name)
        if purpose is None or content_type not in purpose.types or len(data) > purpose.max_bytes:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "purpose", "reason": "UNSUPPORTED"}])
        from app.content import Inspected

        upload_id = uuid7()
        await session.execute(text(
            "INSERT INTO upload_sessions (id, owner_id, purpose, content_type, declared_size, object_key, expires_at, "
            "status) VALUES (:id, :o, CAST(:p AS media_purpose), :ct, :sz, :k, now(), 'COMPLETED')"),
            {"id": upload_id, "o": uuid.UUID(owner_id), "p": purpose_name.upper(), "ct": content_type,
             "sz": len(data), "k": f"internal/{upload_id}"})
        media_id = await self._store_object(session, owner_id=uuid.UUID(owner_id), purpose_name=purpose_name,
                                            upload_id=upload_id, inspected=Inspected(content_type, data))
        return str(media_id), len(data)

    # ------------------------------------------------------------------ delete (API-15-004, BR-IDN-007)
    async def delete(self, session: AsyncSession, media_id: str, actor_id: str | None, roles: frozenset[str] = frozenset(),
                     internal: bool = False) -> bool:
        row = await self._object(session, media_id)
        if not internal and str(row.owner_id) != actor_id:
            # visible but not yours: 403; invisible: 404, so ids cannot be probed (AGN-DOC-20 §5.2)
            raise AgnError("PLT_FORBIDDEN" if self.may_read(row, actor_id or "", roles) else "PLT_NOT_FOUND")
        await session.execute(text("UPDATE media_objects SET deleted_at = now(), row_version = row_version + 1 "
                                   "WHERE id = :i"), {"i": row.id})
        await self.store.delete(row.bucket, row.object_key)
        await add_event(session, "platform.audit.recorded.v1", SERVICE, actor_id or SERVICE, {
            "actor_id": actor_id or SERVICE, "actor_role": next(iter(sorted(roles)), "system"),
            "action": "media.delete", "target_type": "media_object", "target_id": str(row.id), "outcome": "success",
            "occurred_at": iso(datetime.now(UTC))})
        return True

    async def on_user_deleted(self, session: AsyncSession, user_id: str) -> int:
        """BR-IDN-007: diagnosis images, voice audio, documents and dealer photos are erased; images inside posts and
        messages stay with the content that others still see."""
        erase = [p.upper() for p, cfg in PURPOSES.items() if cfg.erased_on_account_delete]
        rows = (await session.execute(text(
            "UPDATE media_objects SET deleted_at = now() WHERE owner_id = :o AND deleted_at IS NULL "
            "AND purpose = ANY(CAST(:p AS media_purpose[])) RETURNING bucket, object_key"),
            {"o": uuid.UUID(user_id), "p": erase})).all()
        for r in rows:
            await self.store.delete(r.bucket, r.object_key)
        return len(rows)

    async def expire_uploads(self, session: AsyncSession) -> int:
        rows = (await session.execute(text(
            "UPDATE upload_sessions SET status = 'EXPIRED' WHERE status = 'STARTED' AND expires_at < now() "
            "RETURNING object_key"))).all()
        for r in rows:
            await self.store.delete(self.s.staging_bucket, r.object_key)
        return len(rows)


def media_json(r) -> dict[str, Any]:
    return {"media_id": str(r.id), "purpose": r.purpose.lower(), "content_type": r.content_type,
            "size_bytes": r.size_bytes, "sha256": r.sha256, "width": r.width, "height": r.height,
            "duration_s": r.duration_s, "created_at": iso(r.created_at)}
