"""Image quality (BR-DIS-002), leaf gate (MDL-08, AGN-DOC-16 §7), classifier (MDL-07) and the calibrated decision
rule (BR-DIS-003). Ported from the AGN-DOC-16 prototype."""
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from agn_common.model_integrity import verify_file, verify_model
from PIL import Image, ImageOps

NORM_SIDE = 512
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)
CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


class UnsupportedImage(Exception):
    pass


def decode(raw: bytes, max_bytes: int) -> Image.Image:
    """BR-DIS-001: JPEG or PNG, ≤ 10 MB, EXIF orientation applied (media-service already strips metadata)."""
    if len(raw) > max_bytes:
        raise UnsupportedImage("too_large")
    try:
        im = Image.open(io.BytesIO(raw))
        fmt = im.format
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception as exc:
        raise UnsupportedImage("unreadable") from exc
    if fmt not in ("JPEG", "PNG"):
        raise UnsupportedImage("unsupported_format")
    return im


def quality(im: Image.Image, min_px: int = 224, bright: tuple[float, float] = (40, 220),
            min_lapvar: float = 400.0) -> tuple[str | None, dict]:
    """BR-DIS-002: size, exposure, blur in that order; only the first failure is reported. Blur is measured on a
    512 px, contrast-normalised copy so it depends on neither resolution nor exposure."""
    rgb = np.asarray(im)
    h, w = rgb.shape[:2]
    s = NORM_SIDE / max(h, w)
    small = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float64)
    brightness = float(g.mean())
    gn = (g - g.mean()) / (g.std() + 1e-6) * 50.0
    lap = float(cv2.Laplacian(gn, cv2.CV_64F).var())
    m = {"width": w, "height": h, "brightness": round(brightness, 1), "laplacian_var": round(lap, 1)}
    if min(h, w) < min_px:
        return "TOO_SMALL", m
    if brightness < bright[0]:
        return "TOO_DARK", m
    if brightness > bright[1]:
        return "TOO_BRIGHT", m
    if lap < min_lapvar:
        return "BLURRED", m
    return None, m


def _resize_crop(im: Image.Image, short: int, crop: int, resample=Image.BICUBIC) -> np.ndarray:
    w, h = im.size
    s = short / min(w, h)
    im = im.resize((max(crop, round(w * s)), max(crop, round(h * s))), resample)
    w, h = im.size
    left, top = (w - crop) // 2, (h - crop) // 2
    return np.asarray(im.crop((left, top, left + crop, top + crop)), np.float32) / 255.0


def softmax(z: np.ndarray, t: float = 1.0) -> np.ndarray:
    z = np.asarray(z, np.float64) / t
    z = z - z.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


# ------------------------------------------------------------------ MDL-08 leaf gate
class LeafGate:
    def __init__(self, path: Path, threads: int = 2) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        verify_model(path)  # AGN-DOC-20 §10
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.image = ort.InferenceSession(str(path / "image_encoder.onnx"), opts, providers=["CPUExecutionProvider"])
        text = ort.InferenceSession(str(path / "text_encoder.onnx"), opts, providers=["CPUExecutionProvider"])
        cfg = json.loads((path / "prompts.json").read_text())
        self.leaf_n, self.scale = len(cfg["leaf"]), float(cfg.get("logit_scale", 100.0))
        prompts = cfg["leaf"] + cfg["other"]
        tok = Tokenizer.from_file(str(path / "tokenizer.json"))
        tok.enable_padding(pad_id=tok.token_to_id("<|endoftext|>") or 49407, length=77)
        tok.enable_truncation(77)
        enc = tok.encode_batch(prompts)
        ids = np.array([e.ids for e in enc], np.int64)
        mask = np.array([e.attention_mask for e in enc], np.int64)
        t = text.run(None, {"input_ids": ids, "attention_mask": mask})[0]  # text embeddings computed once at start-up
        self.text = t / np.linalg.norm(t, axis=1, keepdims=True)
        self.version = _version(path, f"{path.parent.name}@0.0.0")

    def score(self, im: Image.Image) -> float:
        x = (_resize_crop(im, 224, 224) - CLIP_MEAN) / CLIP_STD
        e = self.image.run(None, {"pixel_values": x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        e = e / np.linalg.norm(e)
        p = softmax(self.scale * (self.text @ e))
        return round(float(p[: self.leaf_n].sum()), 4)  # sum of the leaf prompts' probabilities


# ------------------------------------------------------------------ MDL-07 leaf classifier
@dataclass
class Card:
    """Model card fields the service needs (AGN-DOC-16 §6, §8; AGN-DOC-13 §9.1)."""
    version: str
    classes: list[str]
    temperature: float
    thresholds: dict
    metrics: dict = field(default_factory=dict)
    licence: str = ""
    checksum: str = ""
    run_id: str = ""


class Classifier:
    def __init__(self, path: Path, threads: int = 2) -> None:
        import onnxruntime as ort

        card = load_card(path)
        verify_file(path / "model.onnx", card.checksum)  # the checksum training recorded (AGN-DOC-20 §10)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(path / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.card = card

    def probabilities(self, im: Image.Image) -> np.ndarray:
        x = (_resize_crop(im, 256, 224, Image.BILINEAR) - IMAGENET_MEAN) / IMAGENET_STD
        logits = self.session.run(None, {self.input: x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        return softmax(logits, self.card.temperature)  # temperature-scaled (BR-DIS-003)


def load_card(path: Path) -> Card:
    d = json.loads((path / "card.json").read_text())
    return Card(d["version"], d["classes"], float(d["temperature"]), d["thresholds"], d.get("metrics", {}),
                d.get("licence", ""), d.get("checksum", ""), d.get("run_id", ""))


def _version(path: Path, fallback: str) -> str:
    m = path / "MANIFEST.json"
    if m.exists():
        d = json.loads(m.read_text())
        return f"{d['model_id']}@{d['version']}"
    return fallback


def decide(probs: np.ndarray, classes: list[str], thresholds: dict, crop_hint: str | None = None,
           leaf_score: float = 1.0, gate_min: float = 0.5) -> tuple[str, list[tuple[str, float]]]:
    """BR-DIS-003. Crop hint zeroes other crops and renormalises; top-3 always returned (FR-DIS-004)."""
    if leaf_score < gate_min:
        return "REJECTED", []
    p = np.asarray(probs, np.float64).copy()
    if crop_hint:
        mask = np.array([c.startswith(crop_hint.upper() + "__") for c in classes])
        if mask.any() and p[mask].sum() > 0:
            p = np.where(mask, p, 0.0)
            p = p / p.sum()
    order = np.argsort(-p)[:3]
    top3 = [(classes[i], round(float(p[i]), 4)) for i in order]
    second = top3[1][1] if len(top3) > 1 else 0.0
    margin = round(top3[0][1] - second, 6)  # rounded: 0.60 - 0.45 is 0.1499999… in floating point
    if top3[0][1] < thresholds.get("top1_min", 0.60) or margin < thresholds.get("margin_min", 0.15):
        return "UNSURE", top3
    return ("HEALTHY" if top3[0][0].endswith("__HEALTHY") else "DIAGNOSED"), top3
