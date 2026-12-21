"""Upload rules (BR-DIS-001, BR-VOX-001, NFR-PLT-SEC-005), signed URLs, deletion, account erasure, gRPC contract."""
import io
import struct
import uuid
import wave

import grpc
import pytest
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_proto.agronova.media.v1 import media_pb2 as pb
from agn_proto.agronova.media.v1 import media_pb2_grpc as pbg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image


def jpeg_with_gps(size=(64, 48)) -> bytes:
    img = Image.new("RGB", size, (30, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"                       # Make
    exif[0x8825] = {1: "N", 2: (12.0, 30.0, 0.0)}      # GPSInfo
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif)
    return out.getvalue()


def wav(seconds: float, rate=16000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return out.getvalue()


def upload(client, keys, owner, purpose, content_type, data, declared=None):
    h = keys.headers(owner)
    r = client.post("/api/v1/media/uploads", headers=h,
                    json={"purpose": purpose, "content_type": declared or content_type, "size": len(data)})
    assert r.status_code == 201, r.text
    up = r.json()
    key = up["upload_url"].split("uploads-staging/")[1].split("?")[0]
    client.portal.call(client.app_state.store.put, "uploads-staging", key, data, content_type)
    return client.post(f"/api/v1/media/uploads/{up['upload_id']}/complete", headers=h), up


def test_image_upload_strips_exif_and_is_idempotent(client, keys, db):  # BR-DIS-001
    owner = str(uuid.uuid4())
    r, up = upload(client, keys, owner, "diagnosis_image", "image/jpeg", jpeg_with_gps())
    assert r.status_code == 200, r.text
    m = r.json()
    assert (m["width"], m["height"], m["content_type"]) == (64, 48, "image/jpeg")
    bucket, key = db.execute("SELECT bucket, object_key FROM media_objects").fetchone()
    stored = client.app_state.store.objects[(bucket, key)][0]
    assert bucket == "diagnosis-images" and not Image.open(io.BytesIO(stored)).getexif()
    assert not any(k[0] == "uploads-staging" for k in client.app_state.store.objects)  # staging cleaned
    again = client.post(f"/api/v1/media/uploads/{up['upload_id']}/complete", headers=keys.headers(owner))
    assert again.json()["media_id"] == m["media_id"]


def test_type_is_decided_by_content_not_declaration(client, keys, db):  # NFR-PLT-SEC-005
    r, _ = upload(client, keys, str(uuid.uuid4()), "diagnosis_image", "image/jpeg", b"<html><script>x</script></html>")
    assert r.status_code == 415 and r.json()["error"]["code"] == "DIS_UNSUPPORTED_IMAGE"
    assert db.execute("SELECT status FROM upload_sessions").fetchone()[0] == "REJECTED"  # kept despite the error


def test_start_rejects_wrong_type_and_size(client, keys):
    h = keys.headers()
    gif = client.post("/api/v1/media/uploads", headers=h, json={"purpose": "diagnosis_image", "content_type": "image/gif",
                                                                "size": 10})
    assert gif.status_code == 415 and gif.json()["error"]["rule"] == "BR-DIS-001"
    big = client.post("/api/v1/media/uploads", headers=h, json={"purpose": "diagnosis_image",
                                                                "content_type": "image/jpeg", "size": 11 * 1024 * 1024})
    assert big.status_code == 413 and big.json()["error"]["code"] == "PLT_PAYLOAD_TOO_LARGE"
    tts = client.post("/api/v1/media/uploads", headers=h, json={"purpose": "tts_audio", "content_type": "audio/wav",
                                                                "size": 10})
    assert tts.status_code == 422  # service-generated purpose, not client uploadable


def test_decompression_bomb_refused(client, keys):
    img = Image.new("1", (8000, 6000))  # 48 MP, tiny file
    out = io.BytesIO()
    img.save(out, "PNG")
    r, _ = upload(client, keys, str(uuid.uuid4()), "community_image", "image/png", out.getvalue())
    assert r.status_code == 422 and r.json()["error"]["details"][0]["reason"] == "TOO_MANY_PIXELS"


def test_codec_parameters_in_the_declared_type_are_accepted(client, keys):  # BR-VOX-001, FR-VOX-001
    """Chrome labels a recording "audio/webm;codecs=opus"; comparing the whole string refused every voice question
    from the web client (found by the live E2E voice journey). The signed upload carries the bare media type."""
    owner = str(uuid.uuid4())
    r = client.post("/api/v1/media/uploads", headers=keys.headers(owner), json={
        "purpose": "assistant_audio", "content_type": "audio/webm;codecs=opus", "size": 20_000})
    assert r.status_code == 201, r.text
    assert r.json()["headers"]["Content-Type"] == "audio/webm"
    ok, _ = upload(client, keys, owner, "voice_note", "audio/wav", wav(2.0), declared="audio/wav; codecs=1")
    assert ok.status_code == 200, ok.text


def test_audio_duration_limits(client, keys):  # BR-VOX-001
    owner = str(uuid.uuid4())
    ok, _ = upload(client, keys, owner, "voice_note", "audio/wav", wav(3.0))
    assert ok.status_code == 200 and ok.json()["duration_s"] == 3.0
    short, _ = upload(client, keys, owner, "voice_note", "audio/wav", wav(0.4))
    assert short.json()["error"]["code"] == "VOX_AUDIO_INVALID"
    assert short.json()["error"]["details"][0]["reason"] == "AUDIO_TOO_SHORT"


def _el(eid: int, body: bytes = b"", unknown: bool = False) -> bytes:
    """One EBML element; sizes as 8-byte vints, or the unknown-size marker a live recorder writes."""
    size = b"\x01\xff\xff\xff\xff\xff\xff\xff" if unknown else b"\x01" + len(body).to_bytes(7, "big")
    return eid.to_bytes((eid.bit_length() + 7) // 8, "big") + size + body


def _webm(codecs=("A_OPUS",), duration_ms=None, blocks_ms=(0, 20, 2980)):
    info = _el(0x2AD7B1, (1_000_000).to_bytes(3, "big"))
    if duration_ms is not None:
        info += _el(0x4489, struct.pack(">f", float(duration_ms)))
    tracks = b"".join(_el(0xAE, _el(0xD7, bytes([k + 1])) + _el(0x86, c.encode())) for k, c in enumerate(codecs))
    # a Duration-like byte pattern inside the audio must not be mistaken for the element
    blocks = b"".join(_el(0xA3, b"\x81" + struct.pack(">h", t) + b"\x80" + b"\x44\x89\x84" + b"\x00" * 8)
                      for t in blocks_ms)
    cluster = _el(0x1F43B675, _el(0xE7, b"\x00") + blocks, unknown=True)
    segment = _el(0x18538067, _el(0x1549A966, info) + _el(0x1654AE6B, tracks) + cluster, unknown=True)
    return _el(0x1A45DFA3, _el(0x4282, b"webm")) + segment


def test_webm_duration_and_codec():  # BR-VOX-001
    from app.content import Rejected, audio_duration, webm_info
    # MediaRecorder (Chrome): no Info/Duration, unknown sizes; the duration comes from the last block (+ one frame)
    assert abs(audio_duration(_webm(), "audio/webm") - 3.0) < 1e-6
    assert abs(audio_duration(_webm(duration_ms=12_500), "audio/webm") - 12.5) < 1e-6
    assert webm_info(_webm(codecs=("A_OPUS", "V_VP8")))[1] == ["A_OPUS", "V_VP8"]
    for bad in (_webm(codecs=("A_VORBIS",)), _webm(codecs=("A_OPUS", "A_OPUS"))):
        with pytest.raises(Rejected):
            audio_duration(bad, "audio/webm")
    assert audio_duration(_webm()[:60], "audio/webm") is None  # truncated before any block


def test_signed_url_access_policy(client, keys):  # API-15-003
    owner, other = str(uuid.uuid4()), str(uuid.uuid4())
    diag, _ = upload(client, keys, owner, "diagnosis_image", "image/jpeg", jpeg_with_gps())
    post_img, _ = upload(client, keys, owner, "community_image", "image/jpeg", jpeg_with_gps())
    mine = client.get(f"/api/v1/media/{diag.json()['media_id']}", headers=keys.headers(owner))
    loc = mine.headers["location"]
    assert mine.status_code == 302 and "attachment" in loc and "X-Amz-Expires=600" in loc
    # a private object the caller cannot read is not found, so ids cannot be probed (AGN-DOC-20 §5.2)
    assert client.get(f"/api/v1/media/{diag.json()['media_id']}", headers=keys.headers(other)).status_code == 404
    assert client.get(f"/api/v1/media/{post_img.json()['media_id']}", headers=keys.headers(other)).status_code == 302
    assert client.get(f"/api/v1/media/{uuid.uuid4()}", headers=keys.headers(owner)).status_code == 404


def test_delete_and_account_erasure(client, keys, db):  # API-15-004, BR-IDN-007
    owner = str(uuid.uuid4())
    diag, _ = upload(client, keys, owner, "diagnosis_image", "image/jpeg", jpeg_with_gps())
    post_img, _ = upload(client, keys, owner, "community_image", "image/jpeg", jpeg_with_gps())
    voice, _ = upload(client, keys, owner, "voice_note", "audio/wav", wav(2))
    assert client.delete(f"/api/v1/media/{diag.json()['media_id']}", headers=keys.headers()).status_code == 404
    assert client.delete(f"/api/v1/media/{diag.json()['media_id']}", headers=keys.headers(owner)).status_code == 204
    assert db.execute("SELECT count(*) FROM outbox_events WHERE event_type = 'platform.audit.recorded.v1'").fetchone()[0] == 1

    async def erase():
        async with client.app_state.sessionmaker() as s, s.begin():
            return await client.app_state.media.on_user_deleted(s, owner)

    assert client.portal.call(erase) == 1  # the voice note; the community image stays with its post
    live = {r[0] for r in db.execute("SELECT purpose FROM media_objects WHERE deleted_at IS NULL")}
    assert live == {"COMMUNITY_IMAGE"} and voice.status_code == 200


@pytest.fixture
async def grpc_target(db_url):
    keys = {n: Ed25519PrivateKey.generate() for n in ("media-service", "speech-language-service", "community-service")}
    pubs = {n: k.public_key() for n, k in keys.items()}
    ids = {n: ServiceIdentity(n, k, pubs) for n, k in keys.items()}
    from types import SimpleNamespace

    from agn_common.db import make_engine, make_sessionmaker
    from agn_common.testing import async_url
    from app.grpc_api import MediaServicer
    from app.service import MediaService
    from app.settings import MediaSettings
    from app.storage import MemoryStore

    engine = make_engine(async_url(db_url))
    state = SimpleNamespace(sessionmaker=make_sessionmaker(engine), media=MediaService(MediaSettings(), MemoryStore()))
    AppShim = SimpleNamespace(state=state)  # the servicer only needs app.state

    srv = grpc_server(ids["media-service"])
    pbg.add_MediaServicer_to_server(MediaServicer(AppShim), srv)
    port = srv.add_insecure_port("127.0.0.1:0")
    await srv.start()
    yield ids, f"127.0.0.1:{port}"
    await srv.stop(None)
    await engine.dispose()


async def test_grpc_put_and_get_object(grpc_target):  # RC-004: speech stores and reads audio
    ids, target = grpc_target
    speech = ServiceClient(ids["speech-language-service"], "media-service", target, pbg.MediaStub)
    put = await speech.call("PutObject", pb.PutObjectRequest(owner_id=str(uuid.uuid4()), purpose="tts_audio",
                                                             content_type="audio/wav", data=wav(1.5)))
    chunks = [c async for c in speech.stream("GetObject", pb.GetObjectRequest(media_id=put.media_id))]
    assert b"".join(c.data for c in chunks) == wav(1.5) and chunks[0].content_type == "audio/wav"
    await speech.close()
    channel = grpc.aio.insecure_channel(target)
    md = [("authorization", f"Bearer {ids['community-service'].token_for('media-service')}"),
          ("x-caller-service", "community-service")]
    with pytest.raises(grpc.aio.AioRpcError) as e:
        await pbg.MediaStub(channel).GetSignedUrl(pb.GetSignedUrlRequest(media_id=put.media_id), metadata=md, timeout=2)
    assert e.value.code() == grpc.StatusCode.PERMISSION_DENIED
    await channel.close()
