"""Seed the load-test data for TS-07 (AGN-DOC-22 §8) into a running stack started with the loadtest override:

  docker compose -f infrastructure/compose/docker-compose.yml -f infrastructure/compose/docker-compose.loadtest.yml \
      --profile all up -d
  python tools/seed_loadtest.py

It writes tests/load/fixtures/ (git-ignored):
  users.json         farmer accounts, registered through identity-service (one per VU, default 200)
  centres.json       district centroids the dealer searches are made around
  leaves.json + *.jpg  leaf photos from the local PlantVillage validation split, for the diagnosis test
  question-30s.wav   a 30 s spoken Hindi farming question (macOS `say` voice Lekha), for the voice test
and inserts 10,000 dealers (NFR-DLR-PERF-001) around the district centroids, plus feed posts. Running it again
replaces the seeded dealers and reuses the accounts. Seeded rows are marked: accounts are named "k6 farmer N",
dealers "k6 dealer N".
"""
import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "load" / "fixtures"
PASSWORD = "Krishi-load-test-2026"
QUESTION = ("नमस्ते। मेरे टमाटर के पौधों की पत्तियों पर भूरे धब्बे आ गए हैं और किनारे पीले हो रहे हैं। पिछले हफ्ते बहुत "
            "बारिश हुई थी। मैंने अभी तक कोई दवा नहीं डाली है। कृपया बताइए कि यह कौन सा रोग है, इसे कैसे रोकें, "
            "और कौन सी दवा कितनी मात्रा में डालनी चाहिए। क्या मुझे संक्रमित पत्तियां तोड़ देनी चाहिए? धन्यवाद।")


def log(msg: str) -> None:
    print(f"[seed] {msg}", flush=True)


def accounts(identity: str, n: int) -> list[dict]:
    users = []
    with httpx.Client(base_url=f"{identity}/api/v1", timeout=30) as http:
        for i in range(n):
            mobile = f"+9190000{i:05d}"
            r = http.post("/auth/register", json={"mobile": mobile, "password": PASSWORD,
                                                  "display_name": f"k6 farmer {i}", "language": "en"})
            if r.status_code == 409:  # already seeded: log in to learn the user id
                r = http.post("/auth/login", json={"identifier": mobile, "password": PASSWORD})
            r.raise_for_status()
            body = r.json()
            users.append({"identifier": mobile, "password": PASSWORD, "user_id": body["user_id"],
                          "access_token": body["access_token"]})
    log(f"{len(users)} accounts ready")
    return users


def dealers(db_url: str, n: int) -> list[dict]:
    categories = ["SEED", "FERTILISER", "PESTICIDE", "EQUIPMENT"]
    with psycopg.connect(db_url) as conn:
        centres = conn.execute("SELECT district_code, ST_Y(centroid::geometry), ST_X(centroid::geometry) "
                               "FROM district_centroids ORDER BY district_code").fetchall()
        conn.execute("DELETE FROM dealer_categories WHERE dealer_id IN "
                     "(SELECT id FROM dealers WHERE shop_name LIKE 'k6 dealer %')")
        conn.execute("DELETE FROM dealers WHERE shop_name LIKE 'k6 dealer %'")
        rnd = random.Random(7)
        rows, cats = [], []
        for i in range(n):
            code, lat, lon = centres[i % len(centres)]
            d = uuid.uuid4()
            rows.append((d, uuid.uuid4(), f"k6 dealer {i}", f"Shop {i}, APMC Road", code,
                         lon + rnd.uniform(-0.3, 0.3), lat + rnd.uniform(-0.3, 0.3)))
            cats += [(d, c) for c in rnd.sample(categories, rnd.randint(1, 3))]
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO dealers (id, user_id, shop_name, address, district_code, location, "
                            "licence_numbers) VALUES (%s, %s, %s, %s, %s, "
                            "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, '[]')", rows)
            cur.executemany("INSERT INTO dealer_categories (dealer_id, category) VALUES (%s, CAST(%s AS dealer_category))",
                            cats)
    log(f"{n} dealers around {len(centres)} district centroids")
    return [{"district": c, "lat": round(lat, 5), "lon": round(lon, 5)} for c, lat, lon in centres]


def posts(base: str, users: list[dict], n: int) -> None:
    rnd = random.Random(11)
    topics = [("Brown spots on tomato leaves", "tomato"), ("Maize leaves turning yellow", "maize"),
              ("Best time to sow ragi?", "ragi"), ("Onion prices this week", "onion")]
    made = 0
    with httpx.Client(base_url=f"{base}/api/v1", timeout=30) as http:
        for i in range(n):
            title, crop = topics[i % len(topics)]
            u = users[i % len(users)]
            r = http.post("/posts", headers={"Authorization": f"Bearer {u['access_token']}"},
                          json={"title": f"{title} ({i})", "body": "Seen after the rains. "
                                f"Field near village {rnd.randint(1, 500)}. Any advice?", "crop_codes": [crop],
                                "language": "en"})
            made += r.status_code == 201
    log(f"{made} feed posts")


def leaves(k: int) -> None:
    src = sorted((ROOT / "ml" / "data" / "prepared" / "val").glob("*/*.jpg"))
    if not src:
        log("no local PlantVillage split (ml/data/prepared/val): copy JPEG leaf photos into tests/load/fixtures "
            "and list them in leaves.json")
        return
    pick = random.Random(3).sample(src, min(k, len(src)))
    names = []
    for i, p in enumerate(pick):
        name = f"leaf-{i}.jpg"
        shutil.copy(p, OUT / name)
        names.append(name)
    (OUT / "leaves.json").write_text(json.dumps(names))
    log(f"{len(names)} leaf photos")


def voice() -> None:
    target = OUT / "question-30s.wav"
    if not (shutil.which("say") and shutil.which("ffmpeg")):
        log("macOS `say` and ffmpeg are needed for the voice fixture; or record a 30 s question as "
            "tests/load/fixtures/question-30s.wav (16 kHz mono)")
        return
    aiff = OUT / "question.aiff"
    subprocess.run(["say", "-v", "Lekha", "-r", "120", "-o", str(aiff), QUESTION], check=True)
    # exactly 30 s: pad with silence or cut (NFR-VOX-PERF-001 is stated for 30 s of audio)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(aiff), "-af", "apad", "-t", "30", "-ar", "16000",
                    "-ac", "1", str(target)], check=True)
    aiff.unlink()
    log("30 s voice question")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=os.environ.get("BASE_URL", "http://localhost:8000"))
    ap.add_argument("--identity-url", default=os.environ.get("IDENTITY_URL", "http://127.0.0.1:8102"))
    ap.add_argument("--dealer-db", default=os.environ.get(
        "AGN_LOADTEST_DEALER_DB", f"postgresql://agn_dealer_app:{os.environ.get('AGN_DB_PASSWORD', 'agn_dev')}"
                                  "@localhost:5433/agn_dealer"))
    ap.add_argument("--users", type=int, default=200)
    ap.add_argument("--dealers", type=int, default=10_000)
    ap.add_argument("--posts", type=int, default=300)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    users = accounts(args.identity_url, args.users)
    (OUT / "users.json").write_text(json.dumps({"users": [{k: u[k] for k in ("identifier", "password", "user_id")}
                                                          for u in users]}, indent=1))
    (OUT / "centres.json").write_text(json.dumps(dealers(args.dealer_db, args.dealers)))
    posts(args.base_url, users, args.posts)
    leaves(12)
    voice()
    log(f"fixtures in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
