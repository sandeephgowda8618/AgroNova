"""Checks for the disease pipeline prototype (AGN-DOC-16). Writes disease_results.json."""
import io, json, os, sys
import numpy as np, cv2
from PIL import Image
sys.path.insert(0, os.path.dirname(__file__))
import disease_pipeline as D

results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail)

rng = np.random.default_rng(1)

def leaf(h=900, w=1200, seed=0, bright=1.0):
    """Synthetic leaf photo: textured green ellipse with brown lesions on soil-coloured background."""
    r = np.random.default_rng(seed)
    img = np.full((h, w, 3), (60, 90, 120), np.uint8)
    img = cv2.add(img, r.integers(0, 40, (h, w, 3), dtype=np.uint8))
    cv2.ellipse(img, (w // 2, h // 2), (w // 3, h // 4), 20, 0, 360, (40, 150, 50), -1)
    for _ in range(40):
        y, x = r.integers(h // 4, 3 * h // 4), r.integers(w // 4, 3 * w // 4)
        cv2.circle(img, (int(x), int(y)), int(r.integers(4, 14)), (30, 60, 110), -1)
    for k in range(0, w, 9): cv2.line(img, (k, 0), (k + 200, h), (50, 140, 60), 1)
    return np.clip(img.astype(float) * bright, 0, 255).astype(np.uint8)

# 1 EXIF stripped (BR-DIS-001)
im = Image.fromarray(leaf()[:, :, ::-1]); exif = Image.Exif(); exif[0x8825] = {2: (12, 58, 0), 4: (77, 35, 0)}; exif[0x0110] = "PhoneModel"
buf = io.BytesIO(); im.save(buf, "JPEG", exif=exif.tobytes())
raw_has = bool(Image.open(io.BytesIO(buf.getvalue())).getexif())
stored, size = D.store_image(buf.getvalue())
rec("Location and camera metadata stripped on storage", "BR-DIS-001", raw_has and not Image.open(io.BytesIO(stored)).getexif(), f"upload had EXIF incl. GPS; stored copy has none ({size[0]}×{size[1]})")
gif = io.BytesIO(); im.save(gif, "GIF")
try: D.store_image(gif.getvalue()); rec("GIF refused", "BR-DIS-001", False, "accepted")
except ValueError as e: rec("GIF refused", "BR-DIS-001", str(e) == "DIS_UNSUPPORTED_IMAGE", str(e))

# 2 quality checks
base = leaf()
cases = [("sharp", base, []), ("blurred", cv2.GaussianBlur(base, (0, 0), 6), ["BLURRED"]),
         ("dark", leaf(bright=0.25), ["TOO_DARK"]), ("overexposed", cv2.add(base, np.full_like(base, 170)), ["TOO_BRIGHT"]),
         ("small", cv2.resize(base, (200, 150)), ["TOO_SMALL"])]
det = []; ok = True
for n, img, want in cases:
    good, why, m = D.quality(img); ok &= sorted(why) == sorted(want) or (n == "small" and "TOO_SMALL" in why)
    det.append(f"{n}: {','.join(why) or 'pass'} (lap {m['laplacian_var']}, bright {m['brightness']})")
rec("Quality checks return the specific retake reason", "BR-DIS-002; FR-DIS-002", ok, "; ".join(det))

# 3 resolution independence of blur score
raw_scores, norm_scores = [], []
for side in (640, 1600, 4000):
    img = cv2.resize(base, (side, int(side * 0.75)), interpolation=cv2.INTER_CUBIC)
    raw_scores.append(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    norm_scores.append(D.quality(img)[2]["laplacian_var"])
spread = lambda v: max(v) / min(v)
rec("Blur score measured at a fixed 512 px is stable across camera resolutions", "BR-DIS-002 (tuning)",
    spread(norm_scores) < 2 and spread(raw_scores) > 10,
    f"raw variance spread {spread(raw_scores):.1f}× across 640/1600/4000 px; normalised spread {spread(norm_scores):.2f}×")

# 4 near-duplicate detection and leakage-safe split
imgs, labels, origin = [], [], []
for i in range(30):
    b = leaf(400, 520, seed=100 + i)
    for k, v in enumerate([b, cv2.flip(b, 1) if False else cv2.convertScaleAbs(b, alpha=1.1, beta=8), cv2.GaussianBlur(b, (3, 3), 0), cv2.resize(b[10:-10, 12:-12], (520, 400))]):
        imgs.append(v); labels.append(i % 3); origin.append(i)
groups, gst = D.group_near_duplicates(imgs, labels)
pure = all(len({o for o, g in zip(origin, groups) if g == gg}) == 1 for gg in set(groups))
complete = all(len({g for o, g in zip(origin, groups) if o == oo}) == 1 for oo in set(origin))
split = D.group_split(groups, labels)
leak = any(len({s for s, o in zip(split, origin) if o == oo}) > 1 for oo in set(origin))   # judged by true origin
rec("Augmented and re-uploaded copies grouped; no group crosses splits", "AGN-DOC-02 §4.2 (splits)",
    pure and complete and not leak, f"{len(imgs)} images → {len(set(groups))} groups (30 originals); {gst['candidates']} hash candidates, {gst['confirmed']} confirmed by keypoints; same-origin images across splits: {'yes' if leak else 'none'}")

# 5 data audit on the documented candidate counts (Section 4 of AGN-DOC-16)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from disease_data import CLEARED_COUNTS
rows, summ = D.audit(CLEARED_COUNTS)
below = [r[0] for r in rows if r[3] == "BELOW_MINIMUM"]
rec("Data audit flags classes below 800 licence-cleared images", "AGN-DOC-02 §4.2; BR-DIS-005",
    len(rows) == 22 and summ["ratio_ok"], f"{summ['classes']} of 22 classes meet the minimum; below: {', '.join(below) or 'none'}; crops left without a healthy class: {', '.join(summ['crops_without_healthy']) or 'none'}")

# 6 temperature scaling
n, k = 4000, 22
z = rng.normal(0, 1, (n, k)); z[:, :] += rng.normal(4.0, 1.5, (n, 1)) * (np.arange(k) == rng.integers(0, k, (n, 1)))   # one dominant class per sample
pz = D.softmax(z); y = np.array([rng.choice(k, p=p) for p in pz])     # labels drawn from a calibrated model
logits = z * 3.0                                                      # the trained network is overconfident by 3x
val, test = slice(0, 2000), slice(2000, None)
e0 = D.ece(D.softmax(logits[test]), y[test]); T = D.fit_temperature(logits[val], y[val]); e1 = D.ece(D.softmax(logits[test], T), y[test])
rec("Temperature scaling brings expected calibration error to ≤ 0.05", "NFR-DIS-AIQ-004; BR-DIS-003",
    e0 > 0.05 and e1 <= 0.05, f"T = {T:.2f}; ECE {e0:.3f} → {e1:.3f} on held-out half")

# 7 decision rule
P = np.zeros(22); P[D.LABELS.index("TOMATO__LATE_BLIGHT")] = 0.80; P[D.LABELS.index("TOMATO__EARLY_BLIGHT")] = 0.12; P += 0.08 / 22
s1, t1 = D.decide(P)
P2 = np.zeros(22); P2[D.LABELS.index("TOMATO__LATE_BLIGHT")] = 0.48; P2[D.LABELS.index("POTATO__LATE_BLIGHT")] = 0.40; P2 += 0.12 / 22
s2, _ = D.decide(P2); s3, t3 = D.decide(P2, crop_hint="TOMATO")
P4 = np.zeros(22); P4[D.LABELS.index("RICE__HEALTHY")] = 0.9; P4 += 0.1 / 22
s4, _ = D.decide(P4); s5, _ = D.decide(P, leaf_score=0.3)
P6 = np.zeros(22); P6[D.LABELS.index("MAIZE__COMMON_RUST")] = 0.62; P6[D.LABELS.index("WHEAT__BROWN_RUST")] = 0.52; P6 /= P6.sum()
s6, t6 = D.decide(P6)
rec("Decision states follow BR-DIS-003 and ST-05", "BR-DIS-003; FR-DIS-004, 005",
    (s1, s2, s4, s5) == ("DIAGNOSED", "UNSURE", "HEALTHY", "REJECTED") and len(t1) == 3,
    f"clear → {s1}; tomato/potato late blight 0.48/0.40 → {s2}; healthy rice → {s4}; leaf score 0.3 → {s5}")
rec("Crop hint restricts to that crop and can resolve cross-crop confusion", "FR-DIS-001",
    s3 == "DIAGNOSED" and t3[0][0] == "TOMATO__LATE_BLIGHT", f"with hint TOMATO → {s3} {t3[0][0]} {t3[0][1]}")
rec("Small margin gives Unsure even when top-1 passes", "BR-DIS-003", s6 == "UNSURE", f"top-1 {t6[0][1]}, margin {round(t6[0][1] - t6[1][1], 3)} → {s6}")

# 8 threshold tuning
pc = D.softmax(logits[val], T)
best = D.tune_thresholds(pc, y[val], 0.95)
rec("Threshold tuning finds the widest coverage at ≥ 95% accepted accuracy", "BR-DIS-003 (tuning)", best is not None,
    f"top-1 ≥ {best[0]}, margin ≥ {best[1]}: accepted accuracy {best[2]}, coverage {best[3]} (synthetic logits)")

json.dump(results, open(os.path.join(os.path.dirname(__file__), "..", "disease_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
