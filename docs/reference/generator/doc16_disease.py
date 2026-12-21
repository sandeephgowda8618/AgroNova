import sys, json, os
from agn_style import *
from registry import MODELS
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto"))
import disease_pipeline as DP
from disease_data import SOURCES, CLEARED_COUNTS, PENDING_ADD

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused16.pdf"
doc = AGNDoc(OUT, "AGN-DOC-16", "Crop Disease Detection\nDesign", "1.0", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
DR = json.load(open(os.path.join(HERE, "disease_results.json")))
QUALITY_MS = 26     # measured: decode + quality checks on a 1600 × 1200 JPEG, 2 vCPU, median of 20
ROWS, SUMM = DP.audit(CLEARED_COUNTS)
BELOW = [r[0] for r in ROWS if r[3] == "BELOW_MINIMUM"]
OK = [r[0] for r in ROWS if r[3] == "OK"]
CROPS_OK = sorted({l.split("__")[0] for l in OK if l.endswith("__HEALTHY")})
WORST = [l for l in OK if l.split("__")[0] in CROPS_OK]          # classes usable if nothing more clears

def nice(lab):
    c, d = lab.split("__"); return c.title(), d.replace("_", " ").capitalize()

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: intake and quality, training-data inventory and audit, preparation, classifier, leaf gate, calibration, decision rule, guidance, feedback, promotion, evaluation; validated by a prototype ({sum(r['ok'] for r in DR)} of {len(DR)} checks). BR-DIS-002 refined (AGN-DOC-04 v1.1)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document designs module M2, crop disease detection in SVC-08 disease-service: how a leaf photo becomes "
            "an honest result (a diagnosis, Healthy, Unsure, or a request to retake), what data the classifier is trained "
            "on and whether that data is sufficient and licensed, and how models are evaluated, promoted and rolled back. "
            "It covers FR-DIS-001 to 011, BR-DIS-001 to 005, NFR-DIS-PERF-001 and NFR-DIS-AIQ-001 to 004, using MDL-07, "
            "MDL-08, MDL-B1 and MDL-B2 from AGN-DOC-13."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-02 Product Requirements Document", "Disease classes and balance rules (§4.2), baseline models (§4.3)"],
             ["AGN-DOC-04 Business Rules Catalogue", "BR-DIS-001 to 005 (v1.1 refines BR-DIS-002)"],
             ["AGN-DOC-06 API and Event Contracts", "API-08-001 to 010; disease events"],
             ["AGN-DOC-07 Sequence and State Diagrams", "SD-03, SD-04, SD-13, ST-05"],
             ["AGN-DOC-10 SQL Query Catalogue", "Q-DIS-001 to 005, Q-AST-008"],
             ["AGN-DOC-13 Local AI Model Integration Plan", "Model inventory, runtimes, promotion gate"]],
            [0.4, 0.6]),
          PageBreak()]

story += [H1("2. Diagnosis Pipeline"),
          T(["Step", "Component", "Processing", "Outcome on failure"],
            [["1 Capture", "Client", "Resize to ≤ 1,600 px longest side; JPEG q85; optional crop selection", "—"],
             ["2 Upload", "media-service", "API-15-001/002, purpose DIAGNOSIS_IMAGE (bucket diagnosis-images); size and type checked (BR-DIS-001)", "DIS_UNSUPPORTED_IMAGE"],
             ["3 Store", "media-service", "Decode, apply EXIF orientation, re-encode without metadata (location removed)", "—"],
             ["4 Quality", "disease-service", "Size, exposure, blur in that order (Section 3)", "DIS_POOR_QUALITY + reason"],
             ["5 Gate", "MDL-08", "Leaf score from zero-shot prompts (Section 7)", "DIS_NOT_A_LEAF (REJECTED)"],
             ["6 Classify", "MDL-07", "22-class logits; temperature-scaled probabilities", "FAILED, retry offered"],
             ["7 Decide", "disease-service", "Crop hint, thresholds (BR-DIS-003)", "UNSURE is a normal result"],
             ["8 Guidance", "knowledge-service", "Cited guidance for the class (Q-AST-008), translated (AGN-DOC-15)", "Result shown without guidance, retry link"],
             ["9 Persist", "disease-service", "diagnoses and predictions rows with model version; event on queued path", "—"]],
            [0.1, 0.16, 0.48, 0.26]),
          H2("2.1 Synchronous and queued paths"),
          P("API-08-001 runs steps 4 to 9 inline (SD-03) when fewer than dis.inference.max_inflight (4) requests are in "
            "progress on the instance, returning 201. Otherwise it returns 202 with state QUEUED, publishes "
            "disease.diagnosis.requested.v1, and a worker on the same service completes the work and publishes "
            "disease.diagnosis.completed.v1, which notification-service turns into an in-app notification (SD-04, FR-DIS-010). "
            "Diagnoses left in QUEUED or PROCESSING beyond 5 minutes are recovered by Q-DIS-002. States follow ST-05."),
          H1("3. Image Intake and Quality"),
          T(["Check (in order)", "Rule (BR-DIS-002, AGN-DOC-04 v1.1)", "Retake guidance shown"],
            [["TOO_SMALL", "Both sides ≥ 224 px", "Move closer so the leaf fills the frame"],
             ["TOO_DARK", "Mean grey level ≥ 40", "Take the photo in daylight or open shade"],
             ["TOO_BRIGHT", "Mean grey level ≤ 220", "Avoid direct sun on the leaf; shade it with your hand"],
             ["BLURRED", "Laplacian variance ≥ 400 on a 512 px, contrast-normalised copy (provisional)", "Hold the phone steady and tap the leaf to focus"]],
            [0.17, 0.43, 0.4], bold_first=True),
          P("Two findings from the prototype changed the rule. Measured on the raw image, the blur score varied 56-fold "
            "between 640 px and 4,000 px versions of the same photo; measured at a fixed 512 px it varied 1.3-fold. Dark "
            "and over-exposed photos also failed the blur check because low contrast lowers the score; normalising contrast "
            "removes this, and reporting only the first failing check gives the farmer one clear instruction. The blur "
            "threshold of 400 is provisional: it is fixed on 500 farmer photos labelled accept or retake by agronomists, "
            "at the value that asks for a retake on ≤ 5% of acceptable photos (OQ-DIS-03).", "small"),
          PageBreak()]

story += [H1("4. Training Data"),
          H2("4.1 Source inventory"),
          P("Every source must have its licence read and recorded before any image is used (ADR-018, AGN-DOC-02 §4.3 rule). "
            "Verified means the licence was read on the source's own page on 20 December 2026."),
          T(["ID", "Source", "Licence", "Setting", "Use"],
            [[s[0].replace("-", "‑"), f"{s[1]}<br/><font size=6.5 color='#666666'>{s[2]}</font>", s[3].replace("-", "‑") + (" ✓" if s[4] else ""), s[5], s[6]] for s in SOURCES],
            [0.08, 0.41, 0.15, 0.15, 0.21]),
          NOTE("PlantVillage is also re-published on Mendeley Data (with augmented copies) under CC0. Because that copy derives "
               "from the original release, the original's CC-BY-SA-3.0 governs. CC-BY-SA permits commercial use with "
               "attribution; whether trained weights are adapted material that must carry the same licence is unsettled, "
               "so attribution goes in the model card and About page, the dataset is never redistributed, and the question "
               "is put to legal review (OQ-DIS-01).", "Licence finding"),
          PageBreak(),
          H2("4.2 Audit against the balance rules"),
          P(f"The audit applies AGN-DOC-02 §4.2 (≥ 800 images per class, cap 1,500, largest ≤ 2× smallest) to licence-verified "
            f"counts. Result: <b>{SUMM['classes']} of 22 classes</b> meet the minimum today."),
          T(["Crop", "Class", "Verified images", "Status", "Further sources if cleared (indicative)"],
            [[*nice(r[0]), f"{r[1]:,}", "OK" if r[3] == "OK" else "<b>Below 800</b>",
              f"{PENDING_ADD[r[0]][0]}: {PENDING_ADD[r[0]][1]}" if r[0] in PENDING_ADD else "—"] for r in ROWS],
            [0.1, 0.27, 0.14, 0.14, 0.35]),
          P(f"After capping at 1,500 the largest-to-smallest ratio of the passing classes is {SUMM['ratio']} (limit 2.0). "
            "Without a healthy class a crop cannot say a leaf is fine, so a crop whose healthy class fails is excluded "
            f"from disease detection entirely; today that affects {', '.join(c.title() for c in SUMM['crops_without_healthy'])} "
            "as well as Wheat, which has no verified source.", "small"),
          H2("4.3 Data freeze decision"),
          T(["Class group", "Position", "Action before the data freeze"],
            [["Potato healthy", "152 verified; large field sets pending licence (DS-04, DS-05)", "Verify DS-04 and DS-05 licences; expected to pass"],
             ["Rice healthy", "No verified source; DS-06 has 771", "Verify DS-06 and find one more field source, or collect with partner KVKs under consent"],
             ["Wheat (3 classes)", "No verified source; pending sources total under 800 for each rust", "Request the John Innes full set (19,172 images) under a data agreement, verify DS-07, DS-08, DS-10"],
             ["Tomato mosaic virus, Maize gray leaf spot", "373 and 513; only small field sets elsewhere", "Search for further licensed sources; otherwise drop"]],
            [0.22, 0.4, 0.38]),
          P("At the data freeze, any class still below 800 is removed from release 1.0, as AGN-DOC-02 §4.2 already "
            "requires, through a change request that updates AGN-DOC-02 §4.2, the class count in this document and the "
            f"disease_classes reference data. Removing classes never pads them with duplicates. The worst case, if nothing more "
            f"clears, is {len(WORST)} classes across {' and '.join(c.title() for c in CROPS_OK)}: Potato and Rice drop out with their "
            f"healthy classes even though their disease classes pass (OQ-DIS-02). All six crops remain in the market scope either way.", "small"),
          PageBreak()]

story += [H1("5. Data Preparation"),
          T(["Stage", "Design"],
            [["Grouping", "Images of the same physical leaf share a group. First the source's own leaf or plant id (PlantVillage leaf_id); then, within each class, 256-bit perceptual-hash candidates (≤ 64 bits apart) confirmed by ORB keypoint matching with a RANSAC homography (≥ 40 inliers)"],
             ["De-duplication", "One image kept per exact-duplicate set; near-duplicates stay grouped rather than deleted"],
             ["Splits", "70 / 15 / 15 train, validation, test by group, stratified by class; seed recorded"],
             ["Field test set", "DS-03 PlantDoc and one held-out field source per crop, never used in training (NFR-DIS-AIQ-002)"],
             ["Balancing", "Classes above 1,500 sampled down by group; class-balanced sampling during training"],
             ["Augmentation", "Random resized crop (scale 0.5–1.0), flips, rotation ±25°, colour jitter, mild blur and JPEG noise; for 40% of lab images the plain background is replaced by field backgrounds after leaf segmentation, so the model cannot learn the background as a shortcut"],
             ["Manifest", "Every image recorded with source, licence, group, split and SHA-256; the manifest version is logged with each training run"]],
            [0.17, 0.83], bold_first=True),
          P("Prototype finding: a perceptual hash alone could not separate edited copies of one leaf from different "
            "similar-looking leaves (the distance ranges overlapped at 64 and 256 bits), so it only proposes candidates and "
            "keypoint matching decides. On the test set, 120 images from 30 originals formed exactly 30 groups.", "small"),
          H1("6. Classifier"),
          T(["Aspect", "Design"],
            [["Model", "MDL-07 leaf-classifier: timm mobilenetv3_large_100 and efficientnet_b0 ImageNet weights (Apache-2.0) both trained; the better on validation macro F1 within the latency budget is the candidate"],
             ["Input", "224 × 224 RGB, ImageNet normalisation; evaluation resize 256 then centre crop"],
             ["Training", "PyTorch on the development Mac (MPS). Head only for 3 epochs at learning rate 1e-3, then full fine-tuning for up to 30 epochs with AdamW, 3e-4, cosine schedule, weight decay 0.05, label smoothing 0.1, early stopping on validation macro F1 (patience 5)"],
             ["Export", "ONNX opset 17; parity check against PyTorch (maximum probability difference ≤ 1e-4 on the validation set); fp32 served, int8 evaluated (OQ-DIS-04)"],
             ["Tracking", "MLflow run with data manifest version, parameters, per-class metrics, confusion matrices (test and field), calibration temperature, thresholds and licence list; registered as leaf-classifier@x.y.z"],
             ["Baselines", "MDL-B1 and MDL-B2 evaluated on the classes they cover, for comparison only (never served)"]],
            [0.15, 0.85], bold_first=True),
          H1("7. Leaf Gate"),
          T(["Aspect", "Design"],
            [["Model", "MDL-08 CLIP ViT-B/32, zero-shot (image and text encoders in ONNX); text embeddings computed once at start-up"],
             ["Leaf prompts", "a close-up photo of a {crop} leaf (for each of the five crops); a photo of a diseased plant leaf; a photo of a green leaf"],
             ["Other prompts", "a photo of a person; a photo of an animal; a photo of a document or screen; a photo of a whole field; a photo of fruit or vegetables; a photo of soil; a photo of a room; a photo of a vehicle"],
             ["Leaf score", "Sum of the softmax probabilities of the leaf prompts (CLIP logit scale 100); rejected below 0.50 (BR-DIS-003)"],
             ["Tuning", "Threshold chosen to reject ≥ 95% of the non-leaf set (NFR-DIS-AIQ-003) while rejecting ≤ 3% of the validation leaves"],
             ["Known limit", "Leaves of unsupported crops pass the gate; the classifier usually returns Unsure for them, and the result screen lists the supported crops (OQ-DIS-05)"]],
            [0.15, 0.85], bold_first=True),
          PageBreak()]

story += [H1("8. Calibration and Decision"),
          T(["Aspect", "Design"],
            [["Calibration", "One temperature per model version fitted on the validation split by minimising negative log-likelihood; ECE ≤ 0.05 on the test split required (NFR-DIS-AIQ-004); vector scaling is the fallback if a temperature cannot meet it"],
             ["Crop hint", "When the user selects a crop, probabilities outside that crop are set to zero and the rest renormalised"],
             ["Decision (BR-DIS-003)", "Gate score < 0.50 → REJECTED. Top-1 < 0.60 or top-1 minus top-2 < 0.15 → UNSURE. Top-1 a healthy class → HEALTHY. Otherwise DIAGNOSED. Top-3 classes always returned (FR-DIS-004)"],
             ["Tuning", "On validation plus field images, choose the pair (top-1 minimum, margin minimum) with the widest coverage whose accepted predictions are ≥ 95% correct; stored in the model card, initial values 0.60 and 0.15"],
             ["Unsure result", "Shows the top-3 with probabilities, photo tips, and Ask an expert (UC-DIS-03, FR-DIS-005)"]],
            [0.17, 0.83], bold_first=True),
          H1("9. Guidance"),
          P("For DIAGNOSED results, disease-service asks knowledge-service for passages tagged with the class's disease "
            "code (Q-AST-008), ranked by the reranker, and returns the top three with citations (FR-DIS-006). No LLM is used, "
            "so guidance is exactly the source text, translated sentence by sentence with the glossary (AGN-DOC-15) and "
            "available as speech (API-08-004). HEALTHY results show prevention passages for the crop; UNSURE results show "
            "guidance for none of the candidates, only the expert route. A CI check confirms every class has at least one "
            "cited guidance document in the active index."),
          H1("10. Feedback and Retraining"),
          T(["Aspect", "Design"],
            [["Labels", "Farmers confirm or correct; experts confirm or correct (FR-DIS-009, API-08-005). Each label records the labeller's role"],
             ["Consent", "Training use only with the user's opt-in, default off; withdrawal removes the images from future exports (BR-DIS-004, API-08-006)"],
             ["Export", "Q-DIS-005 exports expert-confirmed, consented images; farmer-only labels are not used for training"],
             ["Use", "Half of each export goes to the field test set first, so field evaluation grows from real AgroNova photos"],
             ["Cadence", "Retraining is considered when 200 new expert-confirmed images exist or each quarter, whichever comes first"]],
            [0.15, 0.85], bold_first=True),
          H1("11. Versioning, Promotion and Rollback"),
          P("A candidate is promoted only through BR-DIS-005 (API-08-009, SD-13). Promotion runs Q-DIS-004 in one "
            "transaction, publishes disease.model.promoted.v1, which every disease-service instance consumes in its own "
            "consumer group to reload the model, and deletes the agn:disease:active_model cache entry. Rollback "
            "(API-08-010) re-activates the previous version without restarting other services (FR-DIS-011). The two most "
            "recent previous versions stay in the local model store. Each diagnosis records the model version that produced it."),
          PageBreak()]

story += [H1("12. Evaluation"),
          T(["Metric", "Target", "Set"],
            [["Macro F1", "≥ 0.90 (NFR-DIS-AIQ-001)", "Test split"],
             ["Macro F1, field photos", "≥ 0.75, reported separately (NFR-DIS-AIQ-002)", "Field test set"],
             ["Per-class F1", "≥ 0.80 for every class; a class below is flagged in the model card and reviewed before promotion", "Test split"],
             ["Non-leaf rejection", "≥ 95% (NFR-DIS-AIQ-003)", "1,000 non-leaf images from Open Images validation (evaluation only)"],
             ["Leaf false rejection", "≤ 3%", "Validation leaves"],
             ["ECE after calibration", "≤ 0.05 (NFR-DIS-AIQ-004)", "Test split"],
             ["Accepted accuracy and coverage", "≥ 95% correct among non-Unsure results; coverage reported", "Field test set"],
             ["Unsupported-crop leaves", "Share returned as Unsure, reported", "PlantVillage classes of other crops"]],
            [0.27, 0.43, 0.3]),
          H1("13. Latency Budget"),
          T(["Step (NFR-DIS-PERF-001, p95 < 1.5 s)", "Budget"],
            [["Fetch image from media-service", "0.10 s"], [f"Decode and quality checks (measured median {QUALITY_MS} ms)", "0.05 s"],
             ["Gate: CLIP image encoder, CPU", "0.20 s"], ["Classifier, CPU", "0.05 s"], ["Calibration and decision", "< 0.01 s"],
             ["Guidance search and rerank", "0.50 s"], ["Persist", "0.05 s"], ["<b>Total</b>", "<b>0.96 s (headroom 0.54 s)</b>"]],
            [0.7, 0.3]),
          H1("14. Prototype Validation"),
          P("Intake, quality checks, grouping, splitting, the data audit, temperature scaling, the decision rule and threshold "
            "tuning were implemented in proto/disease_pipeline.py and tested on synthetic leaf images and logits "
            "(proto/test_disease.py); the audit uses the inventory in disease_data.py."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in DR], [0.29, 0.16, 0.08, 0.47]),
          P(f"{sum(r['ok'] for r in DR)} of {len(DR)} pass. Findings applied: blur measured at a fixed size with contrast "
            "normalisation and one reported reason (BR-DIS-002 revised); grouping confirmed by keypoints; the data audit "
            "shows seven classes below the minimum on verified data (Section 4).", "small"),
          H1("15. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-DIS-01", "Whether weights trained on CC-BY-SA-3.0 data must carry the same licence", "Legal review before release 1.0"],
             ["OQ-DIS-02", "Final class list after licence checks and data requests", "Data freeze; change request to AGN-DOC-02 §4.2"],
             ["OQ-DIS-03", "Blur threshold on real farmer photos", "Labelled set of 500 photos"],
             ["OQ-DIS-04", "int8 classifier accuracy and latency", "Promotion evaluation"],
             ["OQ-DIS-05", "Explicit handling of unsupported crops", "After the first field evaluation"]],
            [0.13, 0.55, 0.32])]

assert (DP.MIN_PX, DP.MIN_LAPVAR, DP.BRIGHT) == (224, 400.0, (40, 220)) and (DP.GATE_MIN, DP.TOP1_MIN, DP.MARGIN_MIN) == (0.50, 0.60, 0.15)
assert len(DP.LABELS) == 22 and len(CLEARED_COUNTS) == 22
for m in ("MDL-07", "MDL-08", "MDL-B1", "MDL-B2"): assert m in MODELS

if MAIN:
    build(doc, story)
    print("ok")
