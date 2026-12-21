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


def _ebml_duration(data: bytes) -> float | None:
    """WebM: Segment/Info Duration (0x4489, float, in TimecodeScale units; default scale 1 ms)."""
    scale = 1_000_000
    i = data.find(b"\x2a\xd7\xb1")
    if i != -1:
        size_byte = data[i + 3]
        if size_byte & 0x80:
            n = size_byte & 0x7F
            scale = int.from_bytes(data[i + 4:i + 4 + n], "big") or scale
    j = data.find(b"\x44\x89")
    if j == -1:
        return None
    size_byte = data[j + 2]
    if not size_byte & 0x80:
        return None
    n = size_byte & 0x7F
    raw = data[j + 3:j + 3 + n]
    if n == 4:
        value = struct.unpack(">f", raw)[0]
    elif n == 8:
        value = struct.unpack(">d", raw)[0]
    else:
        return None
    return value * scale / 1e9


def audio_duration(data: bytes, content_type: str) -> float | None:
    try:
        if content_type == "audio/wav":
            with wave.open(io.BytesIO(data)) as w:
                return w.getnframes() / float(w.getframerate())
        if content_type == "audio/webm":
            return _ebml_duration(data)
        import mutagen

        f = mutagen.File(io.BytesIO(data))
        return float(f.info.length) if f is not None and f.info else None
    except Exception:
        return None
