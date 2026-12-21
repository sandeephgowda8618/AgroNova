"""Content inspection: type by signature, image re-encoding without metadata, audio duration (NFR-PLT-SEC-005)."""
import io
import struct
import wave
from dataclasses import dataclass

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None  # we enforce our own (lower) limit before decoding


@dataclass
class Inspected:
    content_type: str
    data: bytes
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None


class Rejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def sniff(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if head[4:8] == b"ftyp" and head[8:12] in (b"M4A ", b"mp42", b"isom", b"M4B ", b"dash", b"mp41"):
        return "audio/mp4"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "audio/mpeg"
    return None


def reencode_image(data: bytes, content_type: str, max_megapixels: int) -> Inspected:
    """Check the pixel count before decoding (decompression bombs), then re-encode: drops EXIF and GPS (BR-DIS-001)."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            w, h = probe.size
            if w * h > max_megapixels * 1_000_000:
                raise Rejected("TOO_MANY_PIXELS")
            probe.verify()
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)  # keep the visible orientation, then discard metadata
            out = io.BytesIO()
            if content_type == "image/jpeg":
                img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
            else:  # Pillow writes no EXIF or text chunks to PNG unless asked to
                img.info.pop("exif", None)
                img.save(out, "PNG", optimize=True)
            return Inspected(content_type, out.getvalue(), img.width, img.height)
    except Rejected:
        raise
    except Exception as exc:
        raise Rejected("UNREADABLE_IMAGE") from exc


# EBML element IDs (Matroska/WebM). Masters are walked into; every other element is read or skipped by its size.
_SEGMENT, _INFO, _TRACKS, _TRACK_ENTRY, _CLUSTER, _BLOCK_GROUP = 0x18538067, 0x1549A966, 0x1654AE6B, 0xAE, 0x1F43B675, 0xA0
_MASTERS = {_SEGMENT, _INFO, _TRACKS, _TRACK_ENTRY, _CLUSTER, _BLOCK_GROUP}
_TIMECODE_SCALE, _DURATION, _CODEC_ID, _CLUSTER_TIMECODE = 0x2AD7B1, 0x4489, 0x86, 0xE7
_SIMPLE_BLOCK, _BLOCK = 0xA3, 0xA1
OPUS_FRAME_S = 0.02  # a block's timecode is its start; the last one adds a frame


def _vint(data: bytes, i: int, strip: bool) -> tuple[int, int, bool]:
    """An EBML variable-length integer at i: (value, length, unknown-size marker)."""
    first, n, mask = data[i], 1, 0x80
    while n <= 8 and not first & mask:
        mask >>= 1
        n += 1
    if n > 8:
        raise ValueError("bad EBML vint")
    value = first & (mask - 1) if strip else first
    for k in range(1, n):
        value = (value << 8) | data[i + k]
    return value, n, strip and value == (1 << (7 * n)) - 1


def webm_info(data: bytes) -> tuple[float | None, list[str]]:
    """(duration in seconds, codec ID of each track). Recorders writing a live stream (MediaRecorder in Chrome) leave
    Info/Duration out and use unknown sizes for the Segment and Clusters, so the duration then comes from the last
    block's timecode. Element IDs are found by walking the structure, never by searching the bytes, because the
    audio data can contain any byte pattern."""
    scale, duration, codecs = 1_000_000, None, []
    cluster_tc, last_tc = 0, None
    i, end = 0, len(data)
    try:
        while i < end:
            eid, n, _ = _vint(data, i, strip=False)
            size, m, unknown = _vint(data, i + n, strip=True)
            i += n + m
            if eid in _MASTERS:
                if eid == _TRACK_ENTRY:
                    codecs.append("")
                continue  # children follow directly; an unknown size just means "until the next sibling"
            if unknown or i + size > end:
                break  # a truncated tail: keep what was read
            body = data[i:i + size]
            i += size
            if eid == _TIMECODE_SCALE:
                scale = int.from_bytes(body, "big") or scale
            elif eid == _DURATION and size in (4, 8):
                duration = struct.unpack(">f" if size == 4 else ">d", body)[0]
            elif eid == _CODEC_ID and codecs:
                codecs[-1] = body.decode("ascii", "replace")
            elif eid == _CLUSTER_TIMECODE:
                cluster_tc = int.from_bytes(body, "big")
            elif eid in (_SIMPLE_BLOCK, _BLOCK):
                _, tn, _ = _vint(body, 0, strip=True)
                t = cluster_tc + struct.unpack(">h", body[tn:tn + 2])[0]
                last_tc = t if last_tc is None else max(last_tc, t)
    except (IndexError, ValueError, struct.error):
        pass
    if duration is not None:
        return duration * scale / 1e9, codecs
    if last_tc is not None:
        return last_tc * scale / 1e9 + OPUS_FRAME_S, codecs
    return None, codecs


def audio_duration(data: bytes, content_type: str) -> float | None:
    try:
        if content_type == "audio/wav":
            with wave.open(io.BytesIO(data)) as w:
                return w.getnframes() / float(w.getframerate())
        if content_type == "audio/webm":  # BR-VOX-001: WebM must carry exactly one stream, and it must be Opus
            duration, codecs = webm_info(data)
            if not codecs:
                return None  # no track list read: unreadable, not a wrong codec
            if codecs != ["A_OPUS"]:
                raise Rejected("UNSUPPORTED_TYPE")
            return duration
        import mutagen

        f = mutagen.File(io.BytesIO(data))
        if f is None or not f.info:
            return None
        if content_type == "audio/mp4" and not str(getattr(f.info, "codec", "")).startswith("mp4a"):
            raise Rejected("UNSUPPORTED_TYPE")  # M4A must carry AAC
        return float(f.info.length)
    except Rejected:
        raise
    except Exception:
        return None
