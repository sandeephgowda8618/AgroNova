"""Training-data inventory for the leaf classifier (AGN-DOC-16 §4). Counts are as published by each source,
before de-duplication. 'verified' means the licence was read on the source page on 20 Dec 2026."""

SOURCES = [
    # id, name, where, licence, verified, setting, use
    ("DS-01", "PlantVillage (original release, 54,306 images)", "Hugging Face mohanty/PlantVillage", "CC-BY-SA-3.0", True, "Lab, plain background", "Training"),
    ("DS-02", "Rice Leaf Disease Image Samples (Sethy et al., 5,932 images)", "Mendeley Data 10.17632/fwcj7stb8r.2", "CC BY 4.0", True, "Field, Odisha", "Training"),
    ("DS-03", "PlantDoc (2,569 images, 13 crops)", "GitHub pratikkayal/PlantDoc-Dataset", "CC BY 4.0", True, "Web/field photos", "Field test set only"),
    ("DS-04", "Irish potato imagery (Laizer and Mduma 2025, 58,709 images)", "Zenodo (Data in Brief 111549)", "To verify", False, "Field, Tanzania", "Training if cleared"),
    ("DS-05", "Potato leaf healthy / late blight, Holeta (426 images)", "Mendeley Data 10.17632/v4w72bsts5.2", "To verify", False, "Field, Ethiopia", "Training and field test if cleared"),
    ("DS-06", "Rice Leaf and Crop Disease Detection Dataset (2,508 raw images)", "Mendeley Data 10.17632/g7tcwvshff.1", "To verify", False, "Field, Bangladesh", "Training if cleared"),
    ("DS-07", "Wheat nitrogen deficiency and leaf rust (IARI, 859 leaf-rust-set images)", "Mendeley Data 10.17632/th422bg4yd.1", "To verify", False, "Field, IARI New Delhi", "Training if cleared"),
    ("DS-08", "Wheat Leaf Dataset, Holeta (407 images)", "Mendeley Data 10.17632/wgd66f8n6h.1", "To verify", False, "Field, Ethiopia", "Training if cleared"),
    ("DS-09", "Wheat disease images, small set (999 images; full set of 19,172 on request)", "Zenodo 7573133 (John Innes Centre)", "To verify", False, "Field and glasshouse, UK", "Training if cleared; full set needs an agreement"),
    ("DS-10", "Wheat_Rust_HLSS (healthy, leaf, stem, stripe rust)", "IEEE DataPort 10.21227/v9h1-ba59", "To verify", False, "Field, Maharashtra", "Training if cleared"),
]

# Licence-verified counts per class (DS-01 PlantVillage per-class counts; DS-02 by its published class shares)
CLEARED_COUNTS = {
    "TOMATO__BACTERIAL_SPOT": 2127, "TOMATO__EARLY_BLIGHT": 1000, "TOMATO__LATE_BLIGHT": 1909, "TOMATO__LEAF_MOLD": 952,
    "TOMATO__SEPTORIA_LEAF_SPOT": 1771, "TOMATO__YELLOW_LEAF_CURL_VIRUS": 5357, "TOMATO__MOSAIC_VIRUS": 373, "TOMATO__HEALTHY": 1591,
    "POTATO__EARLY_BLIGHT": 1000, "POTATO__LATE_BLIGHT": 1000, "POTATO__HEALTHY": 152,
    "MAIZE__COMMON_RUST": 1192, "MAIZE__NORTHERN_LEAF_BLIGHT": 985, "MAIZE__GRAY_LEAF_SPOT": 513, "MAIZE__HEALTHY": 1162,
    "RICE__BACTERIAL_LEAF_BLIGHT": 1584, "RICE__BROWN_SPOT": 1602, "RICE__LEAF_BLAST": 1441, "RICE__HEALTHY": 0,
    "WHEAT__BROWN_RUST": 0, "WHEAT__YELLOW_RUST": 0, "WHEAT__HEALTHY": 0,
}

# Additional images if every 'to verify' source clears (indicative; DS-09 small set split across its five classes)
PENDING_ADD = {
    "POTATO__HEALTHY": ("DS-04, DS-05", "> 800"), "RICE__HEALTHY": ("DS-06", "771"),
    "WHEAT__BROWN_RUST": ("DS-07, DS-09, DS-10", "≈ 570 + DS-10"), "WHEAT__YELLOW_RUST": ("DS-08, DS-09, DS-10", "≈ 410 + DS-10"),
    "WHEAT__HEALTHY": ("DS-07, DS-08, DS-09, DS-10", "≈ 790 + DS-10"),
    "TOMATO__MOSAIC_VIRUS": ("DS-03 (test only)", "—"), "MAIZE__GRAY_LEAF_SPOT": ("DS-03 (test only)", "—"),
}
