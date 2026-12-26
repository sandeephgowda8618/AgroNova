"""Seed a running Compose stack with the data the end-to-end, failure-injection and load suites need.

  .venv/bin/python tools/seed_dev.py [--base http://localhost:8000/api/v1] [--days 730]

Everything goes through the real paths. Accounts are registered through identity, and their profiles come from the
registration event. Knowledge documents are uploaded to media as PDFs, admitted by knowledge-service and indexed by
its pipeline. Price history is loaded by market-data-service's archive backfill (FR-MKT-002), and forecasts come from
a manual forecasting run (UC-MKT-07). Running it again changes nothing that is already there.

The documents and prices are synthetic and labelled so: they exist to exercise the platform, not to advise anyone.
Never load them into a deployment farmers use.
"""
from __future__ import annotations

import argparse
import csv
import io
import math
import pathlib
import subprocess
import sys
import time
from datetime import date, timedelta

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infrastructure" / "compose" / "docker-compose.yml")]
ADMIN = {"identifier": "admin@agronova.local", "password": "Krishi-control-2026"}  # Compose defaults
PASSWORD = "Krishi-e2e-test-2026"
# E2E accounts: one per journey language (AGN-DOC-22 §5: English plus one other language)
FARMERS = [{"mobile": "+919800000001", "display_name": "Ravi Kumar", "language": "en"},
           {"mobile": "+919800000002", "display_name": "Lakshmi Devi", "language": "kn"},
           {"mobile": "+919800000003", "display_name": "Suresh Yadav", "language": "hi"},  # voice journey (hi speech)
           # RC-050: tests/load/bench.js only, so a benchmark never meets the hourly question limit (30) left used
           # by journeys or manual testing on the accounts above
           {"mobile": "+919800000011", "display_name": "Bench English", "language": "en"},
           {"mobile": "+919800000012", "display_name": "Bench Kannada", "language": "kn"},
           {"mobile": "+919800000013", "display_name": "Bench Hindi", "language": "hi"}]
LABEL = "AgroNova synthetic test corpus. Written to exercise the platform; it is not agronomic advice."
PUBLISHER = "AgroNova test corpus"
DOCUMENTS = [
    ("Tomato early blight (test document)", ["tomato"], ["TOMATO_EARLY_BLIGHT"],
     "Early blight of tomato shows brown spots with concentric rings on older leaves. Remove affected leaves, "
     "avoid overhead watering and keep spacing for air flow. Rotate crops for two seasons."),
    ("Tomato irrigation (test document)", ["tomato"], [],
     "Water tomatoes early in the morning at the base of the plant. Keep soil evenly moist; uneven watering "
     "causes blossom end rot. Mulch reduces evaporation in hot weeks."),
    ("Potato late blight (test document)", ["potato"], ["POTATO_LATE_BLIGHT"],
     "Late blight of potato spreads in cool humid weather. Use certified seed, destroy volunteer plants and "
     "consult the local extension officer before any spray."),
    ("Paddy blast (test document)", ["paddy"], [],
     "Rice blast causes spindle-shaped lesions with grey centres. Balanced nitrogen, resistant varieties and "
     "field sanitation lower the risk."),
]
# Synthetic history: (commodity, market) with a base modal price in rupees per quintal
SERIES = [("Tomato", "Kolar", 1800), ("Tomato", "Bangalore", 2000), ("Tomato", "Hubli (Amaragol)", 1700),
          ("Onion", "Bangalore", 2400), ("Onion", "Hubli (Amaragol)", 2200), ("Potato", "Bangalore", 2100)]


def log(msg: str) -> None:
    print(f"[seed-dev] {msg}", flush=True)


def wait_ready(http: httpx.Client, timeout_s: int = 180) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if http.post("/auth/login", json=ADMIN).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit("the gateway or identity-service is not answering; start the stack first")


def token(http: httpx.Client, identifier: str, password: str) -> str:
    r = http.post("/auth/login", json={"identifier": identifier, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


def farmers(http: httpx.Client) -> None:
    for f in FARMERS:
        r = http.post("/auth/register", json={**f, "password": PASSWORD})
        if r.status_code not in (201, 409):
            r.raise_for_status()
        t = token(http, f["mobile"], PASSWORD)
        for _ in range(30):  # the profile arrives with the identity.user.registered event
            if http.get("/profiles/me", headers={"Authorization": f"Bearer {t}"}).status_code == 200:
                break
            time.sleep(1)
        else:
            raise SystemExit(f"no profile for {f['mobile']}: is the event pipeline running?")
        # Kolar: the seeded prices, forecasts and dealer are there (prices and dealers default to the district)
        http.patch("/profiles/me", headers={"Authorization": f"Bearer {t}"},
                   json={"district_code": "KA-KLR"}).raise_for_status()
    log(f"{len(FARMERS)} farmer accounts with profiles (password {PASSWORD})")


DEALER = {"mobile": "+919800000011", "display_name": "Sri Ganesh Agro (test)", "language": "en"}
DEALER_SHOP = {"shop_name": "Sri Ganesh Agro Centre (test)", "address": "MB Road, Kolar 563101 (synthetic test listing)",
               "district_code": "KA-KLR", "location": {"lat": 13.137, "lon": 78.129},
               "categories": ["seed", "fertiliser"], "licence_numbers": {"seed": "TEST-SEED-001",
                                                                         "fertiliser": "TEST-FERT-001"},
               "opening_hours": {d: [["08:00", "20:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}}


def dealer(http: httpx.Client, admin_auth: dict) -> None:
    """A verified dealer through the real flow (FR-IDN-003): apply with evidence, an admin approves, the dealer role
    arrives with the next token, then the listing is completed (API-12-004)."""
    r = http.post("/auth/register", json={**DEALER, "password": PASSWORD})
    if r.status_code not in (201, 409):
        r.raise_for_status()
    auth = {"Authorization": f"Bearer {token(http, DEALER['mobile'], PASSWORD)}"}
    if http.get("/dealers/me", headers=auth).status_code == 200:
        log("dealer already listed")
        return
    mine = http.get("/verifications/me", headers=auth).json()["items"]
    if not any(a["status"].upper() in ("PENDING", "APPROVED") for a in mine):
        doc = upload(http, auth, pdf("Trade licence (test)", LABEL), "application/pdf", "verification_document")
        http.post("/verifications", headers=auth, json={
            "role": "dealer", "document_media_ids": [doc], "licence_expiry": "2030-03-31",
            "evidence": {"shop_address": DEALER_SHOP["address"],
                         "licences": [{"category": "seed", "number": "TEST-SEED-001"},
                                      {"category": "fertiliser", "number": "TEST-FERT-001"}]}}).raise_for_status()
    for app_ in http.get("/admin/verifications", headers=admin_auth).json()["items"]:
        if app_.get("user_id") == http.post("/auth/login", json={"identifier": DEALER["mobile"],
                                                                  "password": PASSWORD}).json()["user_id"]:
            http.post(f"/admin/verifications/{app_['id']}/decision", headers=admin_auth, json={
                "decision": "approved", "reason": "Synthetic test dealer", "version": app_.get("version")}
                      ).raise_for_status()
    for _ in range(30):  # the role reaches dealer-service by event; a fresh token carries it
        auth = {"Authorization": f"Bearer {token(http, DEALER['mobile'], PASSWORD)}"}
        r = http.put("/dealers/me", headers=auth, json=DEALER_SHOP)
        if r.status_code == 200:
            break
        time.sleep(2)
    r.raise_for_status()
    log(f"dealer listed: {DEALER_SHOP['shop_name']} (login {DEALER['mobile']})")


# questions the official guides answer (RC-048: the tomato-watering test document is retired, and the TNAU tomato
# chapter gives no watering schedule)
VOICE_QUESTIONS = {"en": ("Samantha", "How do I control late blight in potato?"),
                   "hi": ("Lekha", "आलू में पछेती झुलसा रोग का उपचार क्या है?")}


def voice_question() -> None:
    """Spoken questions for the voice journeys (Chrome plays one as the fake microphone), made with macOS voices."""
    for lang, (voice, text) in VOICE_QUESTIONS.items():
        out = ROOT / "tests" / "load" / "fixtures" / f"question-{lang}.wav"
        if out.exists() or sys.platform != "darwin":
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        aiff = out.with_suffix(".aiff")
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        # a second of silence first: recording starts before the page is listening for the file's start; three after:
        # Chrome loops the file, and the journey's 5 s recording must not reach the question's second playing
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", "1", "-i",
                        "anullsrc=r=16000:cl=mono", "-i", str(aiff), "-f", "lavfi", "-t", "3", "-i",
                        "anullsrc=r=16000:cl=mono", "-filter_complex",
                        "[1:a]aresample=16000,aformat=channel_layouts=mono[s];[0:a][s][2:a]concat=n=3:v=0:a=1",
                        str(out)], check=True)
        aiff.unlink()
        log(f"voice question: {out.relative_to(ROOT)}")


def pdf(title: str, body: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(title)
    y = 800
    for line in [title, "", LABEL, "", *wrap(body, 90)]:
        c.drawString(56, y, line)
        y -= 16
    c.save()
    return buf.getvalue()


def wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        if len(cur) + len(word) + 1 > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return [*lines, cur] if cur else lines


def upload(http: httpx.Client, auth: dict, data: bytes, content_type: str, purpose: str) -> str:
    r = http.post("/media/uploads", headers=auth, json={"purpose": purpose, "content_type": content_type,
                                                         "size": len(data)})
    r.raise_for_status()
    s = r.json()
    put = httpx.request(s.get("method", "PUT"), s["upload_url"], content=data, headers=s.get("headers") or {},
                        timeout=60)
    put.raise_for_status()
    done = http.post(f"/media/uploads/{s['upload_id']}/complete", headers=auth)
    done.raise_for_status()
    return done.json()["media_id"]


def documents(http: httpx.Client, auth: dict) -> None:
    existing = {d["title"]: d for d in http.get("/admin/knowledge/documents", headers=auth,
                                                params={"limit": 100}).json().get("items", [])}
    ids = []
    for title, crops, diseases, body in DOCUMENTS:
        if title in existing and existing[title]["status"].upper() != "RETIRED":
            ids.append(existing[title]["document_id"])
            continue
        media_id = upload(http, auth, pdf(title, body), "application/pdf", "knowledge_document")
        r = http.post("/admin/knowledge/documents", headers=auth, json={
            "title": title, "publisher": PUBLISHER, "language": "en", "crop_ids": crops, "disease_codes": diseases,
            "publication_date": "2026-01-01", "licence": "CC0 (synthetic test document)", "media_id": media_id})
        r.raise_for_status()
        ids.append(r.json()["document_id"])
    for did in ids:  # the indexing pipeline runs asynchronously (AGN-DOC-14 §3)
        for _ in range(120):
            st = http.get(f"/admin/knowledge/documents/{did}", headers=auth).json()["status"].upper()
            if st in ("INDEXED", "FAILED"):
                break
            time.sleep(2)
        if st != "INDEXED":
            raise SystemExit(f"document {did} ended {st}")
    log(f"{len(ids)} knowledge documents indexed")


def disease_model(http: httpx.Client, auth: dict) -> None:
    """The installed classifier registers as a candidate; an administrator promotes it (API-08-009), which checks
    its evaluation gates. Without an active model every diagnosis says detection is unavailable."""
    items = http.get("/admin/disease-models", headers=auth).json()["items"]
    if any(m["status"].upper() == "ACTIVE" for m in items):
        log("disease model already active")
        return
    candidate = next((m for m in items if m["status"].upper() == "CANDIDATE"), None)
    if candidate is None:
        raise SystemExit("no disease model installed: run tools/download_models.py")
    http.post(f"/admin/disease-models/{candidate['version']}/promote", headers=auth).raise_for_status()
    log(f"disease model {candidate['version']} promoted")


def prices(days: int) -> None:
    """A seasonal synthetic series per (commodity, market), loaded through the archive backfill."""
    end = date.today() - timedelta(days=1)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["state", "market", "commodity", "variety", "grade", "arrival_date",
                                        "min_price", "max_price", "modal_price", "arrivals_tonnes"])
    w.writeheader()
    for k, (commodity, market, base) in enumerate(SERIES):
        for i in range(days):
            d = end - timedelta(days=days - 1 - i)
            if d.weekday() == 6:  # markets closed on Sundays
                continue
            season = math.sin(2 * math.pi * (d.timetuple().tm_yday / 365.25) + k)
            wobble = math.sin(i * 0.9 + k * 1.7) * 0.03  # deterministic day-to-day noise
            modal = round(base * (1 + 0.25 * season + wobble))
            w.writerow({"state": "Karnataka", "market": market, "commodity": commodity, "variety": "Local",
                        "grade": "FAQ", "arrival_date": d.strftime("%d/%m/%Y"), "min_price": modal - 150,
                        "max_price": modal + 150, "modal_price": modal,
                        "arrivals_tonnes": round(40 + 15 * math.cos(i / 9 + k), 1)})
    local = ROOT / "tests" / "load" / "fixtures" / "synthetic-prices.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(buf.getvalue())
    subprocess.run([*COMPOSE, "cp", str(local), "market-data-service:/tmp/synthetic-prices.csv"], check=True,
                   capture_output=True)
    out = subprocess.run([*COMPOSE, "exec", "-T", "market-data-service", "python", "-m", "app.backfill",
                          "/tmp/synthetic-prices.csv"], check=True, capture_output=True, text=True).stdout
    log(f"price history: {out.strip()}")


def forecasts(http: httpx.Client, auth: dict) -> None:
    probe = "tomato:KA-kolar:modal"  # forecasting's id for Tomato at Kolar (crop:market code:measure)
    if http.get("/forecasts", headers=auth, params={"series_id": probe}).status_code == 200:
        log("forecasts already published")
        return
    r = http.post("/admin/forecasting/runs", headers=auth, json={})
    r.raise_for_status()
    for _ in range(150):  # fitting, selection, publication, then the market read model via events
        time.sleep(4)
        if http.get("/forecasts", headers=auth, params={"series_id": probe}).status_code == 200:
            log(f"forecasts published (run {r.json().get('run_id')})")
            return
    raise SystemExit("no forecast reached market-data-service within 10 minutes")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000/api/v1")
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--skip", nargs="*", default=[], choices=["documents", "prices", "forecasts"])
    a = ap.parse_args()
    with httpx.Client(base_url=a.base, timeout=60) as http:
        wait_ready(http)
        auth = {"Authorization": f"Bearer {token(http, ADMIN['identifier'], ADMIN['password'])}"}
        farmers(http)
        dealer(http, auth)
        disease_model(http, auth)
        voice_question()
        if "documents" not in a.skip:
            documents(http, auth)
        if "prices" not in a.skip:
            prices(a.days)
        if "forecasts" not in a.skip:
            forecasts(http, auth)
    return 0


if __name__ == "__main__":
    sys.exit(main())
