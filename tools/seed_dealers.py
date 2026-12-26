"""Demo input dealers for development, spread around Bengaluru, Kolar and the nearby district centres so the Dealers map
has shops to show from any demo account. Development only: names are fictional, licence numbers start with DEMO-, and
the accounts are demo accounts (+9198000002xx, password as in seed_dev.py).

    python tools/seed_dealers.py            # idempotent: shops already listed are skipped

Everything goes through the real flows: each dealer registers, applies with a licence document, the admin approves
(FR-IDN-003), and the listing is completed (API-12-004). Reviews follow BR-DLR-004: a demo farmer sends an inquiry and a
message, the dealer replies, and only then does the farmer rate the shop.
"""
from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_community import accounts as farmer_accounts  # noqa: E402
from seed_dev import ADMIN, PASSWORD, pdf, upload  # noqa: E402

BASE = "http://localhost:8000/api/v1"
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ALL_DAY = {d: [["08:00", "20:00"]] for d in WEEK}
SPLIT = {**{d: [["09:00", "13:30"], ["15:00", "20:30"]] for d in WEEK[:6]}, "sun": [["09:00", "13:00"]]}
SHUT_SUNDAY = {**{d: [["08:30", "19:30"]] for d in WEEK[:6]}, "sun": []}

# (mobile suffix, shop name, address, district, lat, lon, categories, hours, [(farmer, rating, review)])
DEALERS = [
    (1, "Annapurna Agro Kendra", "Kalasipalya Main Road, Bengaluru 560002", "KA-BLU", 12.9601, 77.5772,
     ["seed", "fertiliser", "pesticide"], SPLIT,
     [("anil", 5, "Good stock of hybrid tomato seed and they explained the spray dose clearly."),
      ("lakshman", 4, "Fair prices. Busy in the morning, go after 11.")]),
    (2, "Raitha Mitra Seeds & Fertilisers", "APMC Yard Road, Yeshwanthpur, Bengaluru 560022", "KA-BLU", 13.0251,
     77.5483, ["seed", "fertiliser"], ALL_DAY,
     [("ramesh", 4, "ಬೀಜ ಚೆನ್ನಾಗಿದೆ, ಬಿಲ್ ಕೊಡುತ್ತಾರೆ."), ("savitha", 5, None)]),
    (3, "Malleshwaram Krishi Seva Kendra", "8th Cross, Malleshwaram, Bengaluru 560003", "KA-BLU", 13.0035, 77.5701,
     ["seed", "pesticide"], SHUT_SUNDAY, [("anil", 4, "Helpful owner, knows which products are approved.")]),
    (4, "Green Valley Farm Equipment", "Bellary Road, Hebbal, Bengaluru 560024", "KA-BLU", 13.0362, 77.5904,
     ["equipment"], SHUT_SUNDAY, [("vikram", 5, "Sprayer pump repaired the same day.")]),
    (5, "Jayanagar Agri Inputs", "11th Main, 4th Block, Jayanagar, Bengaluru 560011", "KA-BLU", 12.9302, 77.5831,
     ["fertiliser", "pesticide"], SPLIT, []),
    (6, "Shivajinagar Seed Depot", "Broadway Road, Shivajinagar, Bengaluru 560051", "KA-BLU", 12.9853, 77.6052,
     ["seed"], ALL_DAY, [("lakshman", 3, "Limited onion varieties this season.")]),
    (7, "Bommanahalli Raitha Sampark", "Hosur Road, Bommanahalli, Bengaluru 560068", "KA-BLU", 12.8792, 77.6551,
     ["seed", "fertiliser", "pesticide", "equipment"], SPLIT,
     [("priya", 5, "Everything in one place, drip parts also available."), ("anil", 4, None)]),
    (8, "Begur Krishi Kendra", "Begur Main Road, Bengaluru 560068", "KA-BLU", 12.8771, 77.6272,
     ["fertiliser"], SHUT_SUNDAY, []),
    (9, "Kolar Raitha Seva Kendra", "APMC Yard, Kolar 563101", "KA-KLR", 13.1302, 78.1401,
     ["seed", "fertiliser", "pesticide"], SPLIT,
     [("ramesh", 5, "ಕೋಲಾರದಲ್ಲಿ ಉತ್ತಮ ಅಂಗಡಿ. ಟೊಮೆಟೊ ಬೀಜ ಸಮಯಕ್ಕೆ ಸಿಗುತ್ತದೆ."), ("savitha", 4, "ಒಳ್ಳೆಯ ಸಲಹೆ ಕೊಡುತ್ತಾರೆ.")]),
    (10, "Doddapete Agro Traders", "Doddapete, Kolar 563101", "KA-KLR", 13.1404, 78.1252, ["fertiliser", "equipment"],
     ALL_DAY, [("ramesh", 4, None)]),
    (11, "Gandhinagar Seeds Kolar", "Gandhinagar, Kolar 563101", "KA-KLR", 13.1501, 78.1183, ["seed", "pesticide"],
     SHUT_SUNDAY, []),
    (12, "Doddaballapur Krishi Kendra", "TB Circle, Doddaballapur 561203", "KA-BLRR", 13.2952, 77.5371,
     ["seed", "fertiliser", "pesticide"], SPLIT, [("vikram", 4, "Good fertiliser stock before sowing time.")]),
    (13, "Rural Agro Equipment Hub", "Nelamangala Road, Doddaballapur 561203", "KA-BLRR", 13.2801, 77.5502,
     ["equipment"], SHUT_SUNDAY, []),
    (14, "Chikkaballapur Raitha Mitra", "BB Road, Chikkaballapur 562101", "KA-CKB", 13.4352, 77.7271,
     ["seed", "fertiliser"], SPLIT, [("sunita", 4, None)]),
    (15, "Ramanagara Agri Centre", "MG Road, Ramanagara 562159", "KA-RMN", 12.7221, 77.2812,
     ["seed", "fertiliser", "pesticide"], ALL_DAY, []),
    (16, "Tumakuru Seed & Fertiliser Store", "BH Road, Tumakuru 572101", "KA-TMK", 13.3402, 77.1013,
     ["seed", "fertiliser"], SHUT_SUNDAY, [("murugan", 5, "Ragi and groundnut seed always in stock.")]),
    (17, "Mysuru Krishi Vikas Kendra", "Sayyaji Rao Road, Mysuru 570001", "KA-MYS", 12.3091, 76.6511,
     ["seed", "fertiliser", "pesticide", "equipment"], SPLIT, [("priya", 4, "Big shop, staff explain the labels.")]),
]


def log(msg: str) -> None:
    print(f"[seed-dealers] {msg}", flush=True)


def public(http: httpx.Client, path: str, body: dict) -> httpx.Response:
    """Sign-up and sign-in are limited to 30 a minute per address (kong.yml); wait the limit out."""
    for _ in range(5):
        r = http.post(path, json=body)
        if r.status_code != 429:
            return r
        wait = int(r.headers.get("Retry-After") or 30)
        log(f"sign-in limit reached, waiting {wait} s")
        time.sleep(wait + 1)
    return r


def login(http: httpx.Client, identifier: str, password: str = PASSWORD) -> tuple[dict, str]:
    r = public(http, "/auth/login", {"identifier": identifier, "password": password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user_id"]


def list_dealer(http: httpx.Client, admin: dict, n: int, name: str, address: str, district: str, lat: float,
                lon: float, cats: list[str], hours: dict) -> tuple[dict, str] | None:
    mobile = f"+91980000{200 + n:04d}"
    r = public(http, "/auth/register", {"mobile": mobile, "display_name": name, "language": "en",
                                        "password": PASSWORD})
    if r.status_code not in (201, 409):
        r.raise_for_status()
    auth, uid = login(http, mobile)
    licences = {c: f"DEMO-{c[:4].upper()}-{n:04d}" for c in cats}
    if http.get("/dealers/me", headers=auth).status_code != 200:
        mine = http.get("/verifications/me", headers=auth).json()["items"]
        if not any(a["status"].upper() in ("PENDING", "APPROVED") for a in mine):
            doc = upload(http, auth, pdf(f"Trade licence (demo) - {name}", "Demo licence for development."),
                         "application/pdf", "verification_document")
            http.post("/verifications", headers=auth, json={
                "role": "dealer", "document_media_ids": [doc], "licence_expiry": "2030-03-31",
                "evidence": {"shop_address": address,
                             "licences": [{"category": c, "number": v} for c, v in licences.items()]}}
                      ).raise_for_status()
        for app_ in http.get("/admin/verifications", headers=admin, params={"limit": 100}).json()["items"]:
            if app_.get("user_id") == uid and app_["status"].upper() == "PENDING":
                http.post(f"/admin/verifications/{app_['id']}/decision", headers=admin, json={
                    "decision": "approved", "reason": "Demo dealer for development", "version": app_.get("version")}
                          ).raise_for_status()
        shop = {"shop_name": name, "address": address, "district_code": district, "location": {"lat": lat, "lon": lon},
                "categories": cats, "licence_numbers": licences, "opening_hours": hours}
        for _ in range(12):  # the dealer role arrives by event; a fresh token carries it
            time.sleep(3)
            auth, _ = login(http, mobile)
            r = http.put("/dealers/me", headers=auth, json=shop)
            if r.status_code == 200:
                break
        if r.status_code != 200:
            log(f"listing refused ({r.status_code}): {name} {r.text[:200]}")
            return None
        log(f"listed {name}")
    return auth, http.get("/dealers/me", headers=auth).json()["dealer_id"]


def review(http: httpx.Client, farmer: dict, dealer: dict, dealer_id: str, cat: str, rating: int,
           text: str | None) -> bool:
    first = http.post(f"/dealers/{dealer_id}/reviews", headers=farmer, json={"rating": rating, "text": text})
    if first.status_code == 201:
        return True
    if any(d.get("field") == "review_id" for d in first.json().get("error", {}).get("details", [])):
        return False  # reviewed on an earlier run
    inq = http.post(f"/dealers/{dealer_id}/inquiries", headers=farmer, json={"category": cat})
    inq.raise_for_status()
    conv = http.post("/conversations", headers=farmer, json={"user_id": inq.json()["dealer_user_id"],
                                                            "context": {"dealer_id": dealer_id, "category": cat}})
    conv.raise_for_status()
    cid = conv.json()["conversation_id"]
    for who, msg in ((farmer, "Is this in stock this week?"), (dealer, "Yes, available. Please visit the shop.")):
        http.post(f"/conversations/{cid}/messages", headers=who, json={
            "client_message_id": str(uuid.uuid4()), "message_type": "text", "text": msg}).raise_for_status()
    for _ in range(10):  # the reply is checked over gRPC (HasDealerReplied); give it a moment
        r = http.post(f"/dealers/{dealer_id}/reviews", headers=farmer, json={"rating": rating, "text": text})
        if r.status_code == 201:
            return True
        time.sleep(1)
    log(f"review refused ({r.status_code}): {r.text[:200]}")
    return False


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=60) as http:
        admin, _ = login(http, ADMIN["identifier"], ADMIN["password"])
        farmers = farmer_accounts(http)
        shops = reviews = 0
        for n, name, address, district, lat, lon, cats, hours, rated in DEALERS:
            got = list_dealer(http, admin, n, name, address, district, lat, lon, cats, hours)
            if not got:
                continue
            shops += 1
            dealer_auth, dealer_id = got
            for who, rating, text in rated:
                reviews += review(http, farmers[who], dealer_auth, dealer_id, cats[0], rating, text)
        log(f"{shops} demo dealers listed, {reviews} new reviews")
    return 0


if __name__ == "__main__":
    sys.exit(main())
