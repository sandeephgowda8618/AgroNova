"""Download open agricultural datasets from AIKosh (aikosh.indiaai.gov.in) into two folders by ML use case.

Usage: AIKOSH_API_KEY=... python tools/aikosh_fetch.py      (key from infrastructure/compose/.env; never committed)

Rules (Optimization and Data Set guidance, §8.3):
  * only datasets this key may download (accessType HOSTED); RESTRICTED ones with high relevance are written to
    restricted_to_request.txt for a manual access request; REDIRECT ones (hosted elsewhere) are listed there too;
  * results are de-duplicated across keyword searches;
  * at most 15 datasets per folder, by relevance then downloads; any archive over 500 MB is skipped;
  * only tabular files are kept (.csv .json .jsonl .xlsx .xls .parquet); scanned PDFs and the like are dropped;
  * summary_llm.md / summary_forecasting.md describe what arrived (rows, columns; date range, frequency, targets).
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import sys
import time
import warnings
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets"
MAX_BYTES = 500 * 1024 * 1024
KEEP = {".csv", ".json", ".jsonl", ".xlsx", ".xls", ".parquet"}
CAP = 15

FOLDERS = {
    "agri_llm_finetune": {
        "keywords": ["Kisan Call Centre", "crop advisory", "pest management", "agriculture QA", "soil health",
                     "farming practices", "AgriKosh"],
        "terms": ["kisan", "kcc", "call centre", "call center", "advisory", "pest", "disease", "soil", "farmer",
                  "query", "question", "scheme", "fertili", "practice", "crop"],
    },
    "crop_forecasting": {
        "keywords": ["mandi price", "commodity price", "crop yield", "crop production", "agriculture weather",
                     "rainfall", "Agmarknet"],
        "terms": ["price", "mandi", "market", "agmarknet", "yield", "production", "area", "rainfall", "weather",
                  "reservoir", "groundwater", "sowing", "arrival", "commodity", "crop"],
    },
}
# AIKosh's keyword search also matches unrelated reports (highway EIAs, census tables): a dataset must mention farming
FARM = re.compile(r"agri|crop|farm|kisan|mandi|harvest|soil|rain|irrigat|horticult|commodit|seed|fertili|pest",
                  re.I)


def log(msg: str) -> None:
    print(f"[aikosh] {msg}", flush=True)


def retry(fn, *a, tries: int = 4, **k):
    for i in range(tries):
        try:
            return fn(*a, **k)
        except Exception as exc:  # noqa: BLE001 - the portal times out under load (HTTP 504); try again
            if i == tries - 1:
                raise
            log(f"  retry {i + 1} after {type(exc).__name__}: {str(exc)[:80]}")
            time.sleep(3 * (i + 1))


def text_of(d: dict) -> str:
    return " ".join([d.get("name") or "", d.get("shortDescription") or "", " ".join(d.get("tags") or [])])


def relevance(d: dict, terms: list[str]) -> float:
    t = text_of(d).lower()
    hits = sum(1 for x in terms if x in t)
    downloads = (d.get("stats") or {}).get("downloads") or 0
    return hits + 0.25 * math.log1p(downloads)


def search(api, key: str, folder: str) -> tuple[list[dict], list[dict]]:
    spec = FOLDERS[folder]
    seen: dict[str, dict] = {}
    for kw in spec["keywords"]:
        for scope in ("permitted", "all"):
            page = 1
            while page <= 3:
                r = retry(api.list_datasets, access_key=key, keyword=kw, size=50, page=page, accessScope=scope)
                rows = r.get("data") or []
                for d in rows:
                    if d["id"] not in seen and FARM.search(text_of(d)):
                        d["_score"] = relevance(d, spec["terms"])
                        d["_keyword"] = kw
                        seen[d["id"]] = d
                if len(rows) < 50:
                    break
                page += 1
    ranked = sorted(seen.values(), key=lambda d: (-d["_score"], -((d.get("stats") or {}).get("downloads") or 0)))
    hosted = [d for d in ranked if d.get("accessType") == "HOSTED"]
    others = [d for d in ranked if d.get("accessType") != "HOSTED"]
    return hosted, others


def portal_url(d: dict) -> str:
    return f"https://aikosh.indiaai.gov.in/home/datasets/{d.get('slug') or d['id']}"


def fetch(api, key: str, d: dict, dest: Path) -> list[Path]:
    size = (d.get("stats") or {}).get("size") or 0
    if size > MAX_BYTES:
        log(f"  skip (archive {size / 1e6:.0f} MB > 500 MB)")
        return []
    url = retry(api.get_dataset_version_download_url, access_key=key, dataset_id=d["id"])
    with httpx.Client(follow_redirects=True, timeout=300) as c:
        data = c.get(url).raise_for_status().content
    if len(data) > MAX_BYTES:
        return []
    dest.mkdir(parents=True, exist_ok=True)
    kept = []
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                name = Path(info.filename)
                if info.is_dir() or name.suffix.lower() not in KEEP or info.file_size > MAX_BYTES:
                    continue
                target = dest / re.sub(r"[^\w.\-]+", "_", "__".join(name.parts[-2:]))
                target.write_bytes(z.read(info))
                kept.append(target)
    else:  # a single file
        ext = Path(httpx.URL(url).path).suffix.lower()
        if ext in KEEP:
            target = dest / f"data{ext}"
            target.write_bytes(data)
            kept.append(target)
    (dest / "SOURCE.json").write_text(json.dumps({
        "id": d["id"], "name": d["name"], "url": portal_url(d), "organisation": (d.get("organization") or {}).get("name"),
        "licence": ((d.get("datasetMetadata") or {}).get("license") or {}).get("name"),
        "matched_keyword": d["_keyword"], "relevance": round(d["_score"], 2)}, indent=1, ensure_ascii=False))
    return kept


# ------------------------------------------------------------------ summaries
def read_table(p: Path):
    import pandas as pd
    ext = p.suffix.lower()
    if ext == ".csv":
        for enc in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(p, encoding=enc, low_memory=False)
            except UnicodeDecodeError:
                continue
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(p)
    if ext == ".parquet":
        return pd.read_parquet(p)
    if ext == ".jsonl":
        return pd.read_json(p, lines=True)
    if ext == ".json":
        try:
            return pd.read_json(p)
        except ValueError:
            return pd.json_normalize(json.loads(p.read_text()))
    raise ValueError(ext)


DATE_COL = re.compile(r"date|year|month|period|time|season", re.I)
TARGET_COL = re.compile(r"price|modal|yield|production|rain|area|arrival|temperature|level|quantity", re.I)


def describe_time(df) -> tuple[str, str, str]:
    import pandas as pd
    cols = [c for c in df.columns if DATE_COL.search(str(c))]
    targets = [str(c) for c in df.columns if TARGET_COL.search(str(c))][:8]
    for c in cols:
        s = df[c].dropna().astype(str)
        if s.empty:
            continue
        if s.str.fullmatch(r"\d{4}(-\d{2,4})?").all():  # years, or agricultural years such as 2022-23
            ys = sorted({int(v[:4]) for v in s})
            return f"{ys[0]}–{ys[-1]}", "yearly", ", ".join(targets) or "-"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            dt = pd.to_datetime(s, errors="coerce", dayfirst=True)
        dt = dt.dropna()
        if len(dt) > 1:
            step = dt.drop_duplicates().sort_values().diff().median()
            freq = "daily" if step <= pd.Timedelta(days=2) else "monthly" if step <= pd.Timedelta(days=40) else "yearly"
            return f"{dt.min().date()} – {dt.max().date()}", freq, ", ".join(targets) or "-"
    wide = [str(c) for c in df.columns if re.search(r"(19|20)\d{2}", str(c))]
    if wide:  # years as columns (e.g. Area-2022-23 … Yield-2026-27)
        ys = sorted({int(m) for c in wide for m in re.findall(r"(?:19|20)\d{2}", c)})
        return f"{ys[0]}–{ys[-1]} (years as columns)", "yearly", ", ".join(sorted({re.split(r'[-_ ]', c)[0] for c in wide}))
    return "-", "-", ", ".join(targets) or "-"


def summarise(folder: str) -> None:
    base = OUT / folder
    lines = []
    # only AIKosh downloads (each folder has a SOURCE.json); other tools write beside them (agmarknet/, weather/)
    files = sorted(p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in KEEP and p.name != "SOURCE.json"
                   and (p.parent / "SOURCE.json").exists())
    if folder == "agri_llm_finetune":
        lines += ["# AIKosh: agricultural knowledge and advisory datasets", "",
                  "For mapping to the grounded instruction-tuning format (context chunk + question → answer).", "",
                  "| Dataset | File | Rows | Columns |", "|---|---|---|---|"]
    else:
        lines += ["# AIKosh: time-series and yield/price forecasting datasets", "",
                  "| Dataset | File | Rows | Date range | Frequency | Target columns |", "|---|---|---|---|---|---|"]
    for p in files:
        src = json.loads((p.parent / "SOURCE.json").read_text()) if (p.parent / "SOURCE.json").exists() else {}
        name = (src.get("name") or p.parent.name).replace("\n", " ").replace("|", "/")
        try:
            df = read_table(p)
        except Exception as exc:  # noqa: BLE001 - reported in the summary
            lines.append(f"| {name} | {p.name} | unreadable ({type(exc).__name__}) | | | |")
            continue
        cols = ", ".join(str(c) for c in df.columns[:15]) + (" …" if len(df.columns) > 15 else "")
        if folder == "agri_llm_finetune":
            lines.append(f"| {name} | {p.name} | {len(df):,} | {cols.replace('|', '/')} |")
        else:
            rng, freq, targets = describe_time(df)
            lines.append(f"| {name} | {p.name} | {len(df):,} | {rng} | {freq} | {targets.replace('|', '/')} |")
    if not files:
        lines.append("| (no tabular files) | | | |")
    out = base / ("summary_llm.md" if folder == "agri_llm_finetune" else "summary_forecasting.md")
    out.write_text("\n".join(lines) + "\n")
    log(f"wrote {out.relative_to(ROOT)} ({len(files)} files)")


def main() -> None:
    if "--summaries" in sys.argv:  # rewrite the two summaries from what is already downloaded
        for folder in FOLDERS:
            summarise(folder)
        return
    key = os.environ.get("AIKOSH_API_KEY")
    if not key:
        sys.exit("AIKOSH_API_KEY is not set (infrastructure/compose/.env)")
    from aikosh.datasets import api
    OUT.mkdir(exist_ok=True)
    restricted: list[str] = []
    taken: set[str] = set()  # one dataset goes to one folder only
    for folder in FOLDERS:
        hosted, others = search(api, key, folder)
        log(f"{folder}: {len(hosted)} open, {len(others)} restricted/external after de-duplication")
        n = 0
        for d in hosted:
            if n >= CAP:
                break
            if d["id"] in taken:
                continue
            dest = OUT / folder / re.sub(r"[^\w\-]+", "_", (d.get("slug") or d["id"]))[:80]
            log(f"  [{n + 1}/{CAP}] {d['name'].strip()[:70]} (score {d['_score']:.1f})")
            try:
                kept = fetch(api, key, d, dest)
            except Exception as exc:  # noqa: BLE001 - one dataset failing does not stop the rest
                log(f"  failed: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            if not kept:
                log("  no tabular files: skipped")
                if dest.exists():
                    for p in dest.iterdir():
                        p.unlink()
                    dest.rmdir()
                continue
            taken.add(d["id"])
            n += 1
        for d in others:
            if d["_score"] >= 2:  # high value: worth asking for
                restricted.append(f"{folder}\t{d.get('accessType')}\t{d['id']}\t{portal_url(d)}\t"
                                  f"{d['name'].strip()}\t(score {d['_score']:.1f})")
        summarise(folder)
    (OUT / "restricted_to_request.txt").write_text(
        "# AIKosh datasets this key cannot download. RESTRICTED: request access on the portal. REDIRECT: hosted on\n"
        "# another site (follow the portal link). folder, access, id, url, name, relevance\n"
        + "\n".join(dict.fromkeys(restricted)) + "\n")
    log(f"restricted/external worth requesting: {len(set(restricted))} (datasets/restricted_to_request.txt)")


if __name__ == "__main__":
    main()
