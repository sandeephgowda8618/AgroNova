"""Audio intake (AGN-DOC-15 §3, BR-VOX-001): validate container and codec, limits, normalise to 16 kHz mono PCM."""
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Accepted (ffprobe container, audio codec) pairs; the container alone is not enough (WebM can carry other codecs).
FORMATS = {("matroska,webm", "opus"): "WebM/Opus", ("wav", "pcm_s16le"): "WAV", ("wav", "pcm_f32le"): "WAV",
           ("mov,mp4,m4a,3gp,3g2,mj2", "aac"): "M4A"}
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.2,areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.2,areverse,dynaudnorm=f=150:g=15")


class AudioInvalid(Exception):
    """VOX_AUDIO_INVALID with a reason: unsupported_format, too_long, too_short, too_large, unreadable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Audio:
    samples: np.ndarray  # float32, 16 kHz mono, silence trimmed
    source_format: str
    duration_s: float
    speech_s: float


def _probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=format_name,duration:stream=codec_type,codec_name,sample_rate,channels", "-of", "json",
                        str(path)], capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise AudioInvalid("unreadable")
    return json.loads(r.stdout)


def intake(data: bytes, max_bytes: int, max_s: float, padding_s: float, min_speech_s: float) -> Audio:
    if len(data) > max_bytes:
        raise AudioInvalid("too_large")
    with tempfile.TemporaryDirectory(prefix="agn-audio-") as tmp:
        src, out = Path(tmp) / "in", Path(tmp) / "out.pcm"
        src.write_bytes(data)
        info = _probe(src)
        streams = info.get("streams", [])
        audio = [s for s in streams if s.get("codec_type") == "audio"]
        if len(streams) != 1 or len(audio) != 1:  # exactly one audio stream
            raise AudioInvalid("unsupported_format")
        fmt = (info["format"]["format_name"], audio[0].get("codec_name"))
        if fmt not in FORMATS:
            raise AudioInvalid("unsupported_format")
        duration = float(info["format"].get("duration") or 0)
        if duration > max_s + padding_s:
            raise AudioInvalid("too_long")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", TRIM, "-ac", "1", "-ar", "16000",
                            "-f", "s16le", str(out)], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AudioInvalid("unreadable")
        raw = out.read_bytes()
    pcm = np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
    speech = len(pcm) / 16000
    if speech < min_speech_s:  # judged on speech after trimming
        raise AudioInvalid("too_short")
    return Audio(pcm, FORMATS[fmt], round(duration, 2), round(speech, 2))


def encode_opus(samples: np.ndarray, rate: int, bitrate: str = "24k") -> bytes:
    """TTS output: Opus 24 kbps mono in an Ogg container (AGN-DOC-15 §8)."""
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                        "-c:a", "libopus", "-b:a", bitrate, "-f", "ogg", "pipe:1"], input=pcm, capture_output=True,
                       timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.decode()[:200])
    return r.stdout
