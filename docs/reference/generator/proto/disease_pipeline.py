"""Prototype of disease-service logic (AGN-DOC-16): image intake, quality checks, near-duplicate detection,
leakage-safe splits, data audit, temperature calibration, decision rule. Classifier and gate are stubs."""
import io, math
import numpy as np, cv2
from PIL import Image

# BR-DIS-002 (tuned measurement: on a normalised 512 px image)
MIN_PX, MIN_LAPVAR, BRIGHT = 224, 400.0, (40, 220)
NORM_SIDE = 512
# BR-DIS-003
GATE_MIN, TOP1_MIN, MARGIN_MIN = 0.50, 0.60, 0.15
# AGN-DOC-02 §4.2 balance rules
MIN_PER_CLASS, MAX_PER_CLASS, MAX_RATIO = 800, 1500, 2.0

CLASSES = {
    "TOMATO": ["BACTERIAL_SPOT", "EARLY_BLIGHT", "LATE_BLIGHT", "LEAF_MOLD", "SEPTORIA_LEAF_SPOT", "YELLOW_LEAF_CURL_VIRUS", "MOSAIC_VIRUS", "HEALTHY"],
    "POTATO": ["EARLY_BLIGHT", "LATE_BLIGHT", "HEALTHY"],
    "MAIZE": ["COMMON_RUST", "NORTHERN_LEAF_BLIGHT", "GRAY_LEAF_SPOT", "HEALTHY"],
    "RICE": ["BACTERIAL_LEAF_BLIGHT", "BROWN_SPOT", "LEAF_BLAST", "HEALTHY"],
    "WHEAT": ["BROWN_RUST", "YELLOW_RUST", "HEALTHY"],
}
LABELS = [f"{c}__{d}" for c, ds in CLASSES.items() for d in ds]
assert len(LABELS) == 22


# ---- intake ----------------------------------------------------------------------------------------
def store_image(raw: bytes):
    """BR-DIS-001: decode, apply EXIF orientation, re-encode JPEG q90 without metadata."""
    im = Image.open(io.BytesIO(raw))
    if im.format not in ("JPEG", "PNG"): raise ValueError("DIS_UNSUPPORTED_IMAGE")
    from PIL import ImageOps
    im = ImageOps.exif_transpose(im).convert("RGB")
    out = io.BytesIO(); im.save(out, "JPEG", quality=90)          # no exif= argument: metadata dropped
    return out.getvalue(), im.size


def quality(img_bgr):
    """BR-DIS-002. Returns (ok, reasons, metrics); reasons hold the single most actionable retake reason.
    Blur is measured on a copy resized to 512 px on the longest side and contrast-normalised (grey std set to 50),
    so the score depends on neither camera resolution nor exposure."""
    h, w = img_bgr.shape[:2]
    s = NORM_SIDE / max(h, w)
    g = cv2.cvtColor(cv2.resize(img_bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float64)
    bright = float(g.mean())
    gn = (g - g.mean()) / (g.std() + 1e-6) * 50.0
    lap = float(cv2.Laplacian(gn, cv2.CV_64F).var())
    m = {"laplacian_var": round(lap, 1), "brightness": round(bright, 1)}
    if min(h, w) < MIN_PX: return False, ["TOO_SMALL"], m
    if bright < BRIGHT[0]: return False, ["TOO_DARK"], m
    if bright > BRIGHT[1]: return False, ["TOO_BRIGHT"], m
    if lap < MIN_LAPVAR: return False, ["BLURRED"], m
    return True, [], m


# ---- dataset preparation ----------------------------------------------------------------------------
def dhash(img_bgr, size=16):
    g = cv2.resize(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY), (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def hamming(a, b): return bin(a ^ b).count("1")


_orb = cv2.ORB_create(1000)


def keypoint_match(a_bgr, b_bgr, min_inliers=40):
    """Confirm a candidate pair: ORB keypoints matched and checked with a RANSAC homography.
    Copies of one photo (exposure, blur, crop, resize) keep many geometrically consistent matches; different leaves do not."""
    ga, gb = (cv2.cvtColor(cv2.resize(x, (512, round(512 * x.shape[0] / x.shape[1]))), cv2.COLOR_BGR2GRAY) for x in (a_bgr, b_bgr))
    ka, da = _orb.detectAndCompute(ga, None); kb, db = _orb.detectAndCompute(gb, None)
    if da is None or db is None or len(ka) < 10 or len(kb) < 10: return 0
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    if len(m) < 10: return 0
    src = np.float32([ka[x.queryIdx].pt for x in m]); dst = np.float32([kb[x.trainIdx].pt for x in m])
    _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
    return int(mask.sum()) if mask is not None else 0


def group_near_duplicates(images, labels, source_group=None, candidate_dist=64, min_inliers=40):
    """Group images that show the same physical leaf. Precedence: (1) the source's own leaf or plant id when it has
    one; (2) within the same class, pairs whose 256-bit perceptual hashes differ by ≤ candidate_dist bits are
    candidates, merged only when keypoint matching confirms them. Returns (groups, stats)."""
    n = len(images); parent = list(range(n))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    if source_group is not None:
        first = {}
        for i, g in enumerate(source_group):
            if g is not None:
                if g in first: parent[find(i)] = find(first[g])
                else: first[g] = i
    hs = [dhash(x) for x in images]; cand = conf = 0
    for i in range(n):
        for j in range(i + 1, n):
            if labels[i] != labels[j] or find(i) == find(j) or hamming(hs[i], hs[j]) > candidate_dist: continue
            cand += 1
            if keypoint_match(images[i], images[j]) >= min_inliers:
                conf += 1; parent[find(i)] = find(j)
    return [find(i) for i in range(n)], {"candidates": cand, "confirmed": conf}


def group_split(groups, labels, fractions=(0.70, 0.15, 0.15), seed=7):
    """Stratified split by group: every member of a group lands in the same split."""
    rng = np.random.default_rng(seed)
    out = {}
    for lab in sorted(set(labels)):
        gs = sorted({g for g, l in zip(groups, labels) if l == lab}); rng.shuffle(gs)
        n = len(gs); a = round(n * fractions[0]); b = a + round(n * fractions[1])
        for k, g in enumerate(gs): out[(lab, g)] = "train" if k < a else ("val" if k < b else "test")
    return [out[(l, g)] for g, l in zip(groups, labels)]


def audit(counts):
    """Apply the AGN-DOC-02 balance rules to licence-cleared, de-duplicated training counts per class.
    Returns per-class status and whether the release set is valid."""
    rows, kept = [], {}
    for lab, n in counts.items():
        if n >= MIN_PER_CLASS:
            kept[lab] = min(n, MAX_PER_CLASS); rows.append((lab, n, kept[lab], "OK"))
        else:
            rows.append((lab, n, 0, "BELOW_MINIMUM"))
    crops_without_healthy = sorted({l.split("__")[0] for l in kept} - {l.split("__")[0] for l in kept if l.endswith("HEALTHY")})
    ratio = max(kept.values()) / min(kept.values()) if kept else 0
    return rows, {"classes": len(kept), "ratio": round(ratio, 2), "ratio_ok": ratio <= MAX_RATIO,
                  "crops_without_healthy": crops_without_healthy}


# ---- calibration and decision ---------------------------------------------------------------------
def softmax(z, T=1.0):
    z = np.asarray(z, float) / T; z -= z.max(axis=-1, keepdims=True); e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


def ece(probs, y, bins=15):
    conf, pred = probs.max(1), probs.argmax(1); acc = (pred == y).astype(float)
    edges = np.linspace(0, 1, bins + 1); e = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any(): e += m.mean() * abs(acc[m].mean() - conf[m].mean())
    return float(e)


def fit_temperature(logits, y):
    """Temperature scaling: minimise validation NLL over T (golden-section search on log T)."""
    def nll(logT):
        p = softmax(logits, math.exp(logT)); return -np.log(p[np.arange(len(y)), y] + 1e-12).mean()
    a, b = math.log(0.05), math.log(20.0); g = (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    for _ in range(80):
        if nll(c) < nll(d): b = d
        else: a = c
        c, d = b - g * (b - a), a + g * (b - a)
    return math.exp((a + b) / 2)


def decide(probs, labels=LABELS, crop_hint=None, leaf_score=1.0):
    """BR-DIS-003 decision. Crop hint restricts and renormalises to that crop's classes. Returns (state, top3)."""
    if leaf_score < GATE_MIN: return "REJECTED", []
    p = np.asarray(probs, float).copy()
    if crop_hint:
        mask = np.array([l.startswith(crop_hint + "__") for l in labels]); p = np.where(mask, p, 0); p /= p.sum()
    order = np.argsort(-p)[:3]
    top3 = [(labels[i], round(float(p[i]), 3)) for i in order]
    margin = round(top3[0][1] - top3[1][1], 6)     # rounded: 0.60 - 0.45 is 0.1499999… in floating point (AGN-DOC-23 finding)
    if top3[0][1] < TOP1_MIN or margin < MARGIN_MIN: return "UNSURE", top3
    return ("HEALTHY" if top3[0][0].endswith("__HEALTHY") else "DIAGNOSED"), top3


def tune_thresholds(probs, y, target_acc=0.95):
    """Choose (top1_min, margin_min) giving accepted accuracy ≥ target with maximum coverage (selective classification)."""
    best = None
    s = np.sort(probs, 1); top1, margin = s[:, -1], s[:, -1] - s[:, -2]; correct = probs.argmax(1) == y
    for t in np.arange(0.40, 0.96, 0.05):
        for m in np.arange(0.00, 0.51, 0.05):
            acc_mask = (top1 >= t) & (margin >= m)
            if acc_mask.sum() < 20: continue
            acc, cov = correct[acc_mask].mean(), acc_mask.mean()
            if acc >= target_acc and (best is None or cov > best[3]): best = (round(t, 2), round(m, 2), round(acc, 3), round(cov, 3))
    return best
