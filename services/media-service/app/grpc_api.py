"""agronova.media.v1.Media servicer (AGN-DOC-06 §7)."""
from agn_common.db import run_tx
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.media.v1 import media_pb2 as pb
from agn_proto.agronova.media.v1 import media_pb2_grpc as pbg

CHUNK = 256 * 1024


class MediaServicer(pbg.MediaServicer):
    def __init__(self, app) -> None:
        self.app = app

    @property
    def media(self):
        return self.app.state.media

    async def GetObject(self, request, context):
        try:
            async with self.app.state.sessionmaker() as session:
                data, content_type = await self.media.read_bytes(session, request.media_id)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        for i in range(0, max(len(data), 1), CHUNK):
            first = i == 0
            yield pb.ObjectChunk(data=data[i:i + CHUNK], content_type=content_type if first else "",
                                 size=len(data) if first else 0)

    async def GetSignedUrl(self, request, context):
        try:
            async with self.app.state.sessionmaker() as session:
                url, expires = await self.media.signed_url(session, request.media_id, request.ttl_s or None)
        except AgnError as exc:
            await raise_grpc(context, exc)
        return pb.SignedUrl(url=url, expires_at=expires.isoformat().replace("+00:00", "Z"))

    async def DeleteObject(self, request, context):
        try:
            async with self.app.state.sessionmaker() as session:
                ok = await run_tx(session, lambda: self.media.delete(session, request.media_id, None, internal=True))
        except AgnError as exc:
            if exc.code == "PLT_NOT_FOUND":
                return pb.DeleteObjectResponse(deleted=False)
            await raise_grpc(context, exc)
        return pb.DeleteObjectResponse(deleted=ok)

    async def PutObject(self, request, context):
        try:
            async with self.app.state.sessionmaker() as session:
                media_id, size = await run_tx(session, lambda: self.media.put_internal(
                    session, request.owner_id, request.purpose, request.content_type, request.data))
        except AgnError as exc:
            await raise_grpc(context, exc)
        return pb.PutObjectResponse(media_id=media_id, size=size)
