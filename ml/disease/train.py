"""MDL-07 leaf-classifier training (AGN-DOC-16 §4–§8).

    .venv/bin/python ml/disease/train.py prepare           # audit, group, de-duplicate, split, manifest
    .venv/bin/python ml/disease/train.py train --arch mobilenetv3_large_100
    .venv/bin/python ml/disease/train.py train --arch efficientnet_b0

Data: DS-01 PlantVillage (CC-BY-SA-3.0, pinned revision). The release-1.0 class set follows the AGN-DOC-02 §4.2
balance rules: classes below 800 licence-verified images are removed, and a crop without a passing healthy class is
excluded (AGN-DOC-16 §4.2–4.3, RC-016). The output is a model directory with model.onnx and card.json under
ml/models/leaf-classifier/<version>/, which disease-service registers as a candidate (promotion: BR-DIS-005).
"""
import argparse
import csv
import hashlib
import io
import json
import math
import random
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "ml" / "data"
ZIP = DATA / "plantvillage" / "data.zip"
LEAF_MAP = DATA / "plantvillage" / "leaf_grouping" / "leaf-map.json"
PREP = DATA / "prepared"
STORE = ROOT / "ml" / "models" / "leaf-classifier"
SEED = 7
MIN_PER_CLASS, MAX_PER_CLASS, MAX_RATIO = 800, 1500, 2.0  # AGN-DOC-02 §4.2

# PlantVillage folder → AGN-DOC-02 §4.2 class code (the in-scope crops only)
PV_TO_AGN = {
    "Tomato___Bacterial_spot": "TOMATO__BACTERIAL_SPOT", "Tomato___Early_blight": "TOMATO__EARLY_BLIGHT",
    "Tomato___Late_blight": "TOMATO__LATE_BLIGHT", "Tomato___Leaf_Mold": "TOMATO__LEAF_MOLD",
    "Tomato___Septoria_leaf_spot": "TOMATO__SEPTORIA_LEAF_SPOT",
    "Tomato___Tomato_Yellow_Leaf_Curl_Virus": "TOMATO__YELLOW_LEAF_CURL_VIRUS",
    "Tomato___Tomato_mosaic_virus": "TOMATO__MOSAIC_VIRUS", "Tomato___healthy": "TOMATO__HEALTHY",
    "Potato___Early_blight": "POTATO__EARLY_BLIGHT", "Potato___Late_blight": "POTATO__LATE_BLIGHT",
    "Potato___healthy": "POTATO__HEALTHY",
    "Corn_(maize)___Common_rust_": "MAIZE__COMMON_RUST", "Corn_(maize)___Northern_Leaf_Blight": "MAIZE__NORTHERN_LEAF_BLIGHT",
    "Corn_(maize)___Cercospora_leaf_spot Gray_leaf_spot": "MAIZE__GRAY_LEAF_SPOT", "Corn_(maize)___healthy": "MAIZE__HEALTHY",
}


def log(msg: str) -> None:
    print(f"[train] {msg}", flush=True)


# ------------------------------------------------------------------ prepare (§4.2, §5)
def _group_key(name: str) -> str:
    """PlantVillage file names end with an image id ('<uuid>___RS_Erly.B 7557.JPG'); the leaf map is keyed by that id
    in lower case and names the physical leaf it shows ('Tomato___Early_blight:::146.0')."""
    stem = Path(name).stem
    tail = stem.split("___", 1)[-1]
    return re.sub(r"\s+", " ", tail.lower().replace("_final_masked", "").strip())


def audit(counts: dict[str, int]) -> tuple[list[str], list[dict]]:
    rows, kept = [], {}
    for code, n in sorted(counts.items()):
        ok = n >= MIN_PER_CLASS
        rows.append({"class": code, "verified": n, "status": "OK" if ok else "BELOW_800"})
        if ok:
            kept[code] = min(n, MAX_PER_CLASS)
    crops_ok = {c.split("__")[0] for c in kept if c.endswith("__HEALTHY")}
    release = sorted(c for c in kept if c.split("__")[0] in crops_ok)  # a crop needs its healthy class
    for r in rows:
        if r["status"] == "OK" and r["class"] not in release:
            r["status"] = "CROP_WITHOUT_HEALTHY"
    ratio = max(kept[c] for c in release) / min(kept[c] for c in release)
    if ratio > MAX_RATIO:
        raise SystemExit(f"balance ratio {ratio:.2f} > {MAX_RATIO}")
    return release, rows


def prepare() -> None:
    if not ZIP.exists():
        raise SystemExit(f"missing {ZIP}: download mohanty/PlantVillage first")
    leaf_map = json.loads(LEAF_MAP.read_text()) if LEAF_MAP.exists() else {}
    known = {k.lower(): k for k in leaf_map}
    by_class: dict[str, list[tuple[str, str, str]]] = defaultdict(list)  # code → [(zip path, sha, group)]
    seen_sha: set[str] = set()
    dupes = 0
    with zipfile.ZipFile(ZIP) as z:
        names = [n for n in z.namelist() if re.search(r"(^|/)color/[^/]+/[^/]+\.(jpe?g|png)$", n, re.I)]
        log(f"{len(names)} colour images in the archive")
        for n in names:
            folder = n.split("/")[-2]
            code = PV_TO_AGN.get(folder)
            if code is None:
                continue
            data = z.read(n)
            sha = hashlib.sha256(data).hexdigest()
            if sha in seen_sha:  # one image kept per exact-duplicate set
                dupes += 1
                continue
            seen_sha.add(sha)
            key = _group_key(n)
            leaves = [v for v in leaf_map.get(known.get(key, ""), []) if v.split(":::")[0] == folder]
            group = f"pv:{leaves[0]}" if leaves else f"img:{sha[:16]}"  # unknown id: its own group
            by_class[code].append((n, sha, group))
    release, rows = audit({c: len(v) for c, v in by_class.items()})
    log(f"exact duplicates dropped: {dupes}")
    for r in rows:
        log(f"  {r['class']:<34} {r['verified']:>5}  {r['status']}")
    log(f"release classes ({len(release)}): {release}")

    rng = random.Random(SEED)
    manifest = []
    for code in release:
        items = by_class[code]
        groups: dict[str, list] = defaultdict(list)
        for it in items:
            groups[it[2]].append(it)
        order = sorted(groups)
        rng.shuffle(order)
        kept_groups, total = [], 0  # cap 1,500 per class, sampled down by group
        for g in order:
            if total >= MAX_PER_CLASS:
                break
            kept_groups.append(g)
            total += len(groups[g])
        n = len(kept_groups)
        a, b = round(n * 0.70), round(n * 0.70) + round(n * 0.15)
        for k, g in enumerate(kept_groups):  # 70/15/15 by group, stratified by class
            split = "train" if k < a else ("val" if k < b else "test")
            for path, sha, group in groups[g]:
                manifest.append({"path": path, "class": code, "group": group, "split": split, "sha256": sha,
                                 "source": "DS-01", "licence": "CC-BY-SA-3.0"})
    PREP.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ZIP) as z:
        for m in manifest:
            out = PREP / m["split"] / m["class"] / f"{m['sha256'][:20]}.jpg"
            if not out.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(m["path"]))
            m["file"] = str(out.relative_to(DATA))
    with (PREP / "manifest.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)
    digest = hashlib.sha256((PREP / "manifest.csv").read_bytes()).hexdigest()[:12]
    (PREP / "audit.json").write_text(json.dumps({"release": release, "audit": rows, "manifest_sha": digest,
                                                 "seed": SEED, "splits": Counter(m["split"] for m in manifest)},
                                                indent=2))
    log(f"manifest {digest}: {Counter(m['split'] for m in manifest)}")


# ------------------------------------------------------------------ augmentation (§5)
def _field_background(w: int, h: int, rng: np.random.Generator) -> Image.Image:
    """Procedural field-like backdrop (soil, foliage, sky tones with blur and noise). RC-016: a licensed set of real
    field backgrounds replaces this when one is cleared."""
    palettes = [[(92, 64, 45), (121, 85, 58), (70, 50, 35)], [(56, 92, 40), (85, 120, 60), (40, 70, 30)],
                [(150, 170, 190), (110, 140, 90), (95, 75, 55)], [(160, 140, 110), (120, 100, 80), (90, 110, 60)]]
    pal = palettes[rng.integers(len(palettes))]
    small = rng.integers(0, len(pal), (rng.integers(3, 9), rng.integers(3, 9)))
    img = np.array(pal, np.float32)[small]
    img = np.asarray(Image.fromarray(img.astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32)
    img += rng.normal(0, 14, img.shape)
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    return out.filter(ImageFilter.GaussianBlur(float(rng.uniform(1, 4))))


def _replace_background(im: Image.Image, rng: np.random.Generator) -> Image.Image:
    """Segment the leaf from PlantVillage's plain background (saturation and difference from the border colour),
    then paste it on a field-like backdrop so the plain background cannot become a shortcut."""
    import cv2
    a = np.asarray(im.convert("RGB"))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    border = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    diff = np.linalg.norm(a.astype(np.float32) - bg, axis=2)
    mask = ((hsv[..., 1] > 45) | (diff > 40)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n <= 1:
        return im
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    leaf = (labels == biggest)
    if leaf.mean() < 0.08:
        return im
    soft = cv2.GaussianBlur(leaf.astype(np.float32), (7, 7), 0)[..., None]
    back = np.asarray(_field_background(a.shape[1], a.shape[0], rng), np.float32)
    return Image.fromarray((a * soft + back * (1 - soft)).astype(np.uint8))


class LeafDataset:
    def __init__(self, rows: list[dict], classes: list[str], train: bool, bg_prob: float = 0.4) -> None:
        import torchvision.transforms as T
        self.rows, self.idx, self.train, self.bg_prob = rows, {c: i for i, c in enumerate(classes)}, train, bg_prob
        norm = T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
        if train:
            self.tf = T.Compose([T.RandomResizedCrop(224, scale=(0.5, 1.0)), T.RandomHorizontalFlip(),
                                 T.RandomVerticalFlip(), T.RandomRotation(25), T.ColorJitter(0.3, 0.3, 0.3, 0.03),
                                 T.ToTensor(), norm])
        else:
            self.tf = T.Compose([T.Resize(256), T.CenterCrop(224), T.ToTensor(), norm])
        self.rng = np.random.default_rng(SEED)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int):
        r = self.rows[i]
        im = Image.open(DATA / r["file"]).convert("RGB")
        if self.train:
            rng = np.random.default_rng((SEED, i, int(time.time() * 1e6) % 2**31))
            if rng.random() < self.bg_prob:
                im = _replace_background(im, rng)
            if rng.random() < 0.2:
                im = im.filter(ImageFilter.GaussianBlur(float(rng.uniform(0.3, 1.2))))
            if rng.random() < 0.3:  # JPEG noise
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=int(rng.integers(35, 80)))
                im = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
        return self.tf(im), self.idx[r["class"]]


# ------------------------------------------------------------------ metrics and calibration (§8)
def softmax(z: np.ndarray, t: float = 1.0) -> np.ndarray:
    z = z / t
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def macro_f1(y: np.ndarray, pred: np.ndarray, k: int) -> tuple[float, list[float]]:
    f1s = []
    for c in range(k):
        tp = int(((pred == c) & (y == c)).sum())
        fp = int(((pred == c) & (y != c)).sum())
        fn = int(((pred != c) & (y == c)).sum())
        f1s.append(2 * tp / max(2 * tp + fp + fn, 1))
    return float(np.mean(f1s)), f1s


def ece(probs: np.ndarray, y: np.ndarray, bins: int = 15) -> float:
    conf, pred = probs.max(1), probs.argmax(1)
    acc = (pred == y).astype(float)
    e = 0.0
    edges = np.linspace(0, 1, bins + 1)
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            e += m.mean() * abs(acc[m].mean() - conf[m].mean())
    return float(e)


def fit_temperature(logits: np.ndarray, y: np.ndarray) -> float:
    def nll(log_t: float) -> float:
        p = softmax(logits, math.exp(log_t))
        return float(-np.log(p[np.arange(len(y)), y] + 1e-12).mean())
    a, b, g = math.log(0.05), math.log(20.0), (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    for _ in range(80):
        if nll(c) < nll(d):
            b = d
        else:
            a = c
        c, d = b - g * (b - a), a + g * (b - a)
    return math.exp((a + b) / 2)


def tune_thresholds(probs: np.ndarray, y: np.ndarray, target: float = 0.95) -> dict:
    """Widest coverage whose accepted predictions are ≥ 95 % correct; initial values 0.60 / 0.15 if they qualify."""
    s = np.sort(probs, 1)
    top1, margin, correct = s[:, -1], s[:, -1] - s[:, -2], probs.argmax(1) == y
    best = None
    for t in np.arange(0.40, 0.96, 0.05):
        for m in np.arange(0.00, 0.51, 0.05):
            mask = (top1 >= t) & (margin >= m)
            if mask.sum() < 20:
                continue
            acc, cov = float(correct[mask].mean()), float(mask.mean())
            if acc >= target and (best is None or cov > best["coverage"]):
                best = {"top1_min": round(float(t), 2), "margin_min": round(float(m), 2), "accepted_accuracy": round(acc, 4),
                        "coverage": round(cov, 4)}
    floor = {"top1_min": 0.60, "margin_min": 0.15}  # never looser than the BR-DIS-003 initial values
    if best is None:
        return {**floor, "accepted_accuracy": None, "coverage": None}
    best["top1_min"] = max(best["top1_min"], floor["top1_min"])
    best["margin_min"] = max(best["margin_min"], floor["margin_min"])
    return best


# ------------------------------------------------------------------ train (§6)
def train(arch: str, epochs: int, head_epochs: int, patience: int, batch: int, workers: int, version: str | None) -> None:
    import timm
    import torch
    from torch.utils.data import DataLoader, WeightedRandomSampler

    audit_info = json.loads((PREP / "audit.json").read_text())
    classes = audit_info["release"]
    rows = list(csv.DictReader((PREP / "manifest.csv").open()))
    split = {s: [r for r in rows if r["split"] == s] for s in ("train", "val", "test")}
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    torch.manual_seed(SEED)
    log(f"{arch} on {device}; classes {len(classes)}; " + ", ".join(f"{k} {len(v)}" for k, v in split.items()))

    counts = Counter(r["class"] for r in split["train"])
    weights = [1.0 / counts[r["class"]] for r in split["train"]]  # class-balanced sampling
    sampler = WeightedRandomSampler(weights, num_samples=len(weights), replacement=True)
    dl = {"train": DataLoader(LeafDataset(split["train"], classes, True), batch_size=batch, sampler=sampler,
                              num_workers=workers, persistent_workers=workers > 0),
          "val": DataLoader(LeafDataset(split["val"], classes, False), batch_size=128, num_workers=workers),
          "test": DataLoader(LeafDataset(split["test"], classes, False), batch_size=128, num_workers=workers)}

    model = timm.create_model(arch, pretrained=True, num_classes=len(classes)).to(device)
    loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.1)

    def run_eval(loader) -> tuple[np.ndarray, np.ndarray]:
        model.eval()
        outs, ys = [], []
        with torch.no_grad():
            for x, y in loader:
                outs.append(model(x.to(device)).float().cpu().numpy())
                ys.append(y.numpy())
        return np.concatenate(outs), np.concatenate(ys)

    def fit(params, lr: float, n: int, phase: str, stop_patience: int | None) -> float:
        opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.05)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(n * len(dl["train"]), 1))
        best, best_state, bad = -1.0, None, 0
        for ep in range(1, n + 1):
            model.train()
            t0, total, seen = time.time(), 0.0, 0
            for x, y in dl["train"]:
                x, y = x.to(device), y.to(device)
                opt.zero_grad(set_to_none=True)
                loss = loss_fn(model(x), y)
                loss.backward()
                opt.step()
                sched.step()
                total += float(loss) * len(y)
                seen += len(y)
            logits, y = run_eval(dl["val"])
            f1, _ = macro_f1(y, logits.argmax(1), len(classes))
            log(f"{phase} epoch {ep}/{n} loss {total / seen:.4f} val macro F1 {f1:.4f} ({time.time() - t0:.0f}s)")
            if f1 > best:
                best, bad = f1, 0
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
                if stop_patience and bad >= stop_patience:
                    log(f"early stop after {ep} epochs")
                    break
        if best_state is not None:
            model.load_state_dict(best_state)
        return best

    for p in model.parameters():  # head only first
        p.requires_grad = False
    for p in model.get_classifier().parameters():
        p.requires_grad = True
    fit(model.get_classifier().parameters(), 1e-3, head_epochs, "head", None)
    for p in model.parameters():
        p.requires_grad = True
    best_val = fit(model.parameters(), 3e-4, epochs, "full", patience)

    # calibration, thresholds and held-out metrics (§8, BR-DIS-003, NFR-DIS-AIQ-004)
    val_logits, val_y = run_eval(dl["val"])
    temperature = fit_temperature(val_logits, val_y)
    thresholds = tune_thresholds(softmax(val_logits, temperature), val_y)
    test_logits, test_y = run_eval(dl["test"])
    test_probs = softmax(test_logits, temperature)
    test_f1, per_class = macro_f1(test_y, test_probs.argmax(1), len(classes))
    test_ece = ece(test_probs, test_y)
    confusion = np.zeros((len(classes), len(classes)), int)
    for t, p in zip(test_y, test_probs.argmax(1), strict=True):
        confusion[t, p] += 1
    log(f"val F1 {best_val:.4f}; test macro F1 {test_f1:.4f}; ECE {test_ece:.4f}; T {temperature:.3f}; {thresholds}")

    version = version or time.strftime("1.0.0-%Y%m%d%H%M")
    out = STORE / version
    if out.exists():
        raise SystemExit(f"{out} exists: never overwrite a version")
    tmp = STORE / f".{version}.building"
    tmp.mkdir(parents=True, exist_ok=True)
    model.eval().cpu()
    dummy = torch.zeros(1, 3, 224, 224)
    torch.onnx.export(model, (dummy,), str(tmp / "model.onnx"), input_names=["pixel_values"], output_names=["logits"],
                      dynamic_axes={"pixel_values": {0: "batch"}, "logits": {0: "batch"}}, opset_version=17, dynamo=False)

    # parity: maximum probability difference ≤ 1e-4 against PyTorch on validation images
    import onnxruntime as ort
    sess = ort.InferenceSession(str(tmp / "model.onnx"), providers=["CPUExecutionProvider"])
    diffs = []
    with torch.no_grad():
        for i, (x, _) in enumerate(dl["val"]):
            pt = softmax(model(x).numpy(), temperature)
            ox = softmax(sess.run(None, {"pixel_values": x.numpy()})[0], temperature)
            diffs.append(float(np.abs(pt - ox).max()))
            if i >= 3:
                break
    parity = max(diffs)
    if parity > 1e-4:
        raise SystemExit(f"ONNX parity failed: {parity}")
    p95 = latency_p95(tmp, split["test"])
    checksum = hashlib.sha256((tmp / "model.onnx").read_bytes()).hexdigest()
    metrics = {"val_macro_f1": round(best_val, 4), "test_macro_f1": round(test_f1, 4), "ece": round(test_ece, 4),
               "p95_latency_ms": p95, "onnx_parity_max_diff": parity,
               "per_class_f1": dict(zip(classes, [round(f, 4) for f in per_class], strict=True)),
               "confusion_test": confusion.tolist(), "arch": arch, "manifest_sha": audit_info["manifest_sha"],
               "field_macro_f1": None}
    run_id = log_mlflow(arch, version, metrics, thresholds, temperature, audit_info)
    card = {"version": version, "model_id": "leaf-classifier", "classes": classes, "temperature": round(temperature, 4),
            "thresholds": thresholds, "metrics": {k: v for k, v in metrics.items() if v is not None},
            "licence": "Weights: Apache-2.0 base (timm ImageNet); data: PlantVillage CC-BY-SA-3.0 (DS-01), attribution "
                       "in About page; OQ-DIS-01 legal review pending",
            "checksum": checksum, "run_id": run_id, "input": {"size": 224, "resize": 256, "normalise": "imagenet"},
            "intended_use": "Leaf disease classification for tomato and maize (release 1.0 class set, AGN-DOC-16 §4.3)",
            "limitations": "Trained on lab photos with plain backgrounds (augmented); field accuracy unmeasured until "
                           "DS-03 evaluation; unsupported crops usually return Unsure"}
    (tmp / "card.json").write_text(json.dumps(card, indent=2))
    tmp.rename(out)
    log(f"installed {out} (candidate; promote through API-08-009)")


def latency_p95(path: Path, rows: list[dict], n: int = 120) -> float:
    """NFR-DIS-PERF-001: quality checks + leaf gate + classifier on CPU, per image."""
    sys.path.insert(0, str(ROOT / "services" / "disease-service"))
    from app import vision  # noqa: PLC0415

    clf = vision.Classifier.__new__(vision.Classifier)
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    clf.session = ort.InferenceSession(str(path / "model.onnx"), opts, providers=["CPUExecutionProvider"])
    clf.input = "pixel_values"
    clf.card = vision.Card("tmp", [], 1.0, {})
    gate_dir = ROOT / "ml" / "models" / "clip-vit-b32" / "current"
    gate = vision.LeafGate(gate_dir, 2) if (gate_dir / "image_encoder.onnx").exists() else None
    times = []
    for r in rows[:n]:
        raw = (DATA / r["file"]).read_bytes()
        t = time.perf_counter()
        im = vision.decode(raw, 10 * 1024 * 1024)
        vision.quality(im)
        if gate:
            gate.score(im)
        clf.probabilities(im)
        times.append((time.perf_counter() - t) * 1000)
    return round(float(np.percentile(times[5:], 95)), 1)


def log_mlflow(arch: str, version: str, metrics: dict, thresholds: dict, temperature: float, audit_info: dict) -> str:
    try:
        import mlflow
        (ROOT / "ml" / "runs").mkdir(parents=True, exist_ok=True)
        mlflow.set_tracking_uri(f"sqlite:///{ROOT / 'ml' / 'runs' / 'mlflow.db'}")
        mlflow.set_experiment("leaf-classifier")
        with mlflow.start_run(run_name=f"{arch}-{version}") as run:
            params = {"arch": arch, "version": version, "manifest_sha": audit_info["manifest_sha"], "seed": SEED,
                      "temperature": round(temperature, 4)}
            mlflow.log_params({**params, **{f"thr_{k}": v for k, v in thresholds.items()}})
            mlflow.log_metrics({k: v for k, v in metrics.items() if isinstance(v, (int, float))})
            mlflow.log_dict({"audit": audit_info, "per_class_f1": metrics["per_class_f1"],
                             "confusion_test": metrics["confusion_test"]}, "evaluation.json")
            return run.info.run_id
    except Exception as exc:  # tracking must not block a training run
        log(f"mlflow unavailable: {exc!r}")
        return "local"


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    t = sub.add_parser("train")
    t.add_argument("--arch", default="mobilenetv3_large_100", choices=["mobilenetv3_large_100", "efficientnet_b0"])
    t.add_argument("--epochs", type=int, default=30)
    t.add_argument("--head-epochs", type=int, default=3)
    t.add_argument("--patience", type=int, default=5)
    t.add_argument("--batch", type=int, default=64)
    t.add_argument("--workers", type=int, default=6)
    t.add_argument("--version")
    a = ap.parse_args()
    if a.cmd == "prepare":
        prepare()
    else:
        train(a.arch, a.epochs, a.head_epochs, a.patience, a.batch, a.workers, a.version)


if __name__ == "__main__":
    main()
