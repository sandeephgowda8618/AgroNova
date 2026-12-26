"""Official knowledge-base documents (Optimization and Data Set guidance §1; RC-045).

Downloads public extension publications from ICAR and state agricultural universities, keeps only the chapters for
AgroNova's catalogue crops, and admits each one through the platform's own path: upload to media-service as a
knowledge document, then POST /admin/knowledge/documents, which validates, chunks and indexes it (AGN-DOC-14 §3).

These are public government extension materials, not openly licensed. The licence field records each publisher's
own terms, and every answer citing them names the publisher and title, as the assistant already does. ICAR's
"Microbe Based Technologies" compilation (2020), suggested by the guidance, is not loaded: its terms are
non-commercial, which BR-AST-005 does not admit.

    .venv/bin/python tools/load_knowledge.py [--base http://localhost:8000/api/v1]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from seed_dev import ADMIN, token, upload  # noqa: E402  the same login and media upload the dev seed uses

CACHE = ROOT / "datasets" / "knowledge_base"
UA = {"User-Agent": "Mozilla/5.0 (compatible; agri-research-client)"}
TNAU = "Directorate of Agriculture, Chennai and Tamil Nadu Agricultural University, Coimbatore"
TNAU_LICENCE = "Public extension publication of the Government of Tamil Nadu and TNAU; used with attribution"
SOURCES = {
    "tnau_agri": "https://agritech.tnau.ac.in/pdf/AGRICULTURE.pdf",
    "tnau_hort": "https://agritech.tnau.ac.in/pdf/HORTICULTURE.pdf",
    "iiwbr_wheat": "https://www.nitiforstates.gov.in/public-assets/Best_Practices/compendiums_all/WheatCultivationinIndiaPDF.pdf",
    "uasb_pop2025": "https://www.uasbangalore.edu.in/wp-content/uploads/2025/06/technologies-E-2025.pdf",
}
# (source, first page, last page) are physical PDF pages, checked against each guide's contents page. knowledge-service
# tags each document with the diseases it finds named in the text; `diseases` adds MDL-07 classes its tagger misses
# (RC-048: the tomato chapter discusses leaf curl, the whitefly-borne begomovirus PlantVillage calls yellow leaf curl).
# Disease-service guidance is filtered by these tags. No document here covers tomato late blight, Septoria leaf spot,
# bacterial spot or leaf mould, so those diagnoses show no guidance rather than another disease's.
DOCUMENTS = [
    {"title": "Crop Production Guide 2020: Rice", "src": "tnau_agri", "pages": (13, 76), "crops": ["rice"],
     "publisher": TNAU, "date": "2020-01-01", "licence": TNAU_LICENCE},
    {"title": "Crop Production Guide 2020: Maize", "src": "tnau_agri", "pages": (115, 128), "crops": ["maize"],
     "diseases": ["MAIZE__COMMON_RUST", "MAIZE__NORTHERN_LEAF_BLIGHT"], "publisher": TNAU, "date": "2020-01-01",
     "licence": TNAU_LICENCE},
    {"title": "Crop Production Guide 2020: Wheat", "src": "tnau_agri", "pages": (134, 136), "crops": ["wheat"],
     "publisher": TNAU, "date": "2020-01-01", "licence": TNAU_LICENCE},
    {"title": "Crop Production Guide 2020 (Horticulture): Tomato", "src": "tnau_hort", "pages": (71, 76),
     "crops": ["tomato"], "diseases": ["TOMATO__EARLY_BLIGHT", "TOMATO__YELLOW_LEAF_CURL_VIRUS"], "publisher": TNAU,
     "date": "2020-01-01", "licence": TNAU_LICENCE},
    {"title": "Crop Production Guide 2020 (Horticulture): Potato", "src": "tnau_hort", "pages": (148, 151),
     "crops": ["potato"], "publisher": TNAU, "date": "2020-01-01", "licence": TNAU_LICENCE},
    {"title": "Crop Production Guide 2020 (Horticulture): Onion", "src": "tnau_hort", "pages": (163, 169),
     "crops": ["onion"], "publisher": TNAU, "date": "2020-01-01", "licence": TNAU_LICENCE},
    {"title": "Wheat Cultivation in India: Pocket Guide (Extension Bulletin 52)", "src": "iiwbr_wheat", "pages": (4, 41),
     "crops": ["wheat"], "publisher": "ICAR-Directorate of Wheat Research (now ICAR-IIWBR), Karnal", "date": "2014-09-01",
     "licence": "Public ICAR extension bulletin; used with attribution"},
    {"title": "New technologies recommended for inclusion in the Package of Practices (2025)", "src": "uasb_pop2025",
     "pages": None, "crops": ["rice", "maize", "tomato"], "publisher": "University of Agricultural Sciences, Bangalore",
     "date": "2025-06-01", "licence": "Public UAS Bangalore extension publication; used with attribution"},
]


def fetch(name: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / f"{name}.pdf"
    if not out.exists():
        r = httpx.get(SOURCES[name], headers=UA, timeout=300, follow_redirects=True)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF-"):
            raise SystemExit(f"{name}: not a PDF")
        out.write_bytes(r.content)
    return out


def cut(src: Path, pages: tuple[int, int] | None) -> bytes:
    if pages is None:
        return src.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdfseparate", "-f", str(pages[0]), "-l", str(pages[1]), str(src), f"{tmp}/p-%04d.pdf"],
                       check=True, capture_output=True)
        parts = sorted(Path(tmp).glob("p-*.pdf"))
        subprocess.run(["pdfunite", *map(str, parts), f"{tmp}/out.pdf"], check=True, capture_output=True)
        return Path(f"{tmp}/out.pdf").read_bytes()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000/api/v1")
    ap.add_argument("--retire-test-documents", action="store_true",
                    help="retire the synthetic documents tools/seed_dev.py admits (publisher 'AgroNova test corpus')")
    ap.add_argument("--reindex", action="store_true",
                    help="retire and admit every document again, after a change to how documents are split")
    args = ap.parse_args()
    manifest = []
    with httpx.Client(base_url=args.base, timeout=120) as http:
        auth = {"Authorization": f"Bearer {token(http, ADMIN['identifier'], ADMIN['password'])}"}
        docs = http.get("/admin/knowledge/documents", headers=auth, params={"limit": 100}).json().get("items", [])
        # one entry per title, the live copy over retired ones (a title can have several retired copies)
        existing = {d["title"]: d for d in sorted(docs, key=lambda d: d["status"].upper() != "RETIRED")}
        ids = []
        for d in DOCUMENTS:
            src = fetch(d["src"])
            manifest.append({"title": d["title"], "source_url": SOURCES[d["src"]], "pages": d["pages"],
                             "source_sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "licence": d["licence"]})
            current = existing.get(d["title"])
            if current and current["status"].upper() != "RETIRED":
                if not args.reindex and set(d.get("diseases", [])) <= set(current.get("disease_codes") or []):
                    ids.append((d["title"], current["document_id"]))
                    continue
                # disease tags are set at admission: the old copy is retired and the document admitted again
                http.post(f"/admin/knowledge/documents/{current['document_id']}/retire", headers=auth,
                          json={"reason": "re-admitted: split again" if args.reindex else
                                "re-admitted with corrected disease tags (RC-048)"}).raise_for_status()
                print(f"[knowledge] retired {d['title']}", flush=True)
            media_id = upload(http, auth, cut(src, d["pages"]), "application/pdf", "knowledge_document")
            r = http.post("/admin/knowledge/documents", headers=auth, json={
                "title": d["title"], "publisher": d["publisher"], "source_url": SOURCES[d["src"]], "language": "en",
                "crop_ids": d["crops"], "disease_codes": d.get("diseases", []), "publication_date": d["date"],
                "licence": d["licence"], "media_id": media_id})
            if r.status_code >= 400:
                raise SystemExit(f"{d['title']}: {r.status_code} {r.text[:400]}")
            ids.append((d["title"], r.json()["document_id"]))
            print(f"[knowledge] admitted {d['title']}", flush=True)
        if args.retire_test_documents:
            for doc in existing.values():
                if doc["publisher"] == "AgroNova test corpus" and doc["status"].upper() != "RETIRED":
                    http.post(f"/admin/knowledge/documents/{doc['document_id']}/retire", headers=auth,
                              json={"reason": "synthetic test document; official sources loaded (RC-048)"}
                              ).raise_for_status()
                    print(f"[knowledge] retired test document {doc['title']}", flush=True)
        for title, did in ids:  # indexing runs asynchronously
            for _ in range(600):
                doc = http.get(f"/admin/knowledge/documents/{did}", headers=auth).json()
                if doc["status"].upper() in ("INDEXED", "FAILED"):
                    break
                time.sleep(3)
            print(f"[knowledge] {doc['status']:8} {title} ({doc.get('chunk_count', '?')} passages)", flush=True)
    (CACHE / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
