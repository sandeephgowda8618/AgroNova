"""Demo community content for development: questions, answers and votes from demo farmer accounts, in five languages,
spread over the past week so the feed looks lived in. Development only; every account is a demo account
(+9198000001xx, password as in seed_dev.py) and the advice in answers follows the loaded TNAU guides (RC-045).

    python tools/seed_community.py          # idempotent: questions already posted are skipped
    python tools/seed_community.py --base http://localhost:8000/api/v1

Everything goes through the public API (registration, posts, comments, votes), so moderation and limits apply. Only the
timestamps are moved back afterwards, in the community database, so the feed shows activity over several days.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Krishi-e2e-test-2026"  # as tools/seed_dev.py
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infrastructure" / "compose" / "docker-compose.yml")]

FARMERS = {  # key: (mobile, display name, language, district)
    "ramesh": ("+919800000101", "Ramesh Gowda", "kn", "KA-KLR"),
    "savitha": ("+919800000102", "Savitha Naik", "kn", "KA-KLR"),
    "anil": ("+919800000103", "Anil Patil", "en", None),
    "priya": ("+919800000104", "Priya Reddy", "te", None),
    "murugan": ("+919800000105", "Murugan K", "ta", None),
    "sunita": ("+919800000106", "Sunita Devi", "hi", None),
    "vikram": ("+919800000107", "Vikram Singh", "hi", None),
    "lakshman": ("+919800000108", "Lakshman Rao", "en", None),
}

# (author, language, crops, hours ago, title, body, [(commenter, hours after the post, answer)], [voters])
POSTS = [
    ("anil", "en", ["tomato"], 3, "Tomato leaves curling upwards and turning yellow",
     "My hybrid tomato is 40 days old. The top leaves are small, curled up and yellowish. I can see small white insects "
     "under the leaves when I shake the plant. Is this a virus?",
     [("lakshman", 1, "Sounds like leaf curl virus. The white insects are whiteflies and they spread it. Pull out the "
                      "worst plants and put up yellow sticky traps. The TNAU guide also suggests a border of fodder "
                      "sorghum before planting next season."),
      ("ramesh", 2, "Same happened to me last year. Removing the infected plants early saved the rest of the field.")],
     ["lakshman", "ramesh", "savitha"]),
    ("ramesh", "kn", ["tomato"], 6, "ಟೊಮೆಟೊ ಹಣ್ಣಿನ ಕೆಳಭಾಗ ಕಪ್ಪಾಗುತ್ತಿದೆ",
     "ಹಣ್ಣಿನ ಕೆಳಭಾಗದಲ್ಲಿ ಕಪ್ಪು ಕಲೆ ಬರುತ್ತಿದೆ. ನೀರು ಎರಡು ದಿನಕ್ಕೊಮ್ಮೆ ಕೊಡುತ್ತಿದ್ದೇನೆ. ಏನು ಮಾಡಬೇಕು?",
     [("savitha", 2, "ನೀರು ಒಂದೇ ರೀತಿ ಕೊಡಿ, ಒಣಗಿಸಿ ಮತ್ತೆ ಹೆಚ್ಚು ನೀರು ಕೊಡಬೇಡಿ. ಮಲ್ಚಿಂಗ್ ಮಾಡಿದರೆ ತೇವಾಂಶ ಉಳಿಯುತ್ತದೆ.")],
     ["savitha"]),
    ("vikram", "hi", ["wheat"], 9, "गेहूं में पहली सिंचाई कब करें?",
     "बुवाई को 15 दिन हो गए हैं। पहली सिंचाई कब करनी चाहिए? मिट्टी दोमट है।",
     [("sunita", 1, "बुवाई के 20-25 दिन बाद, जब ताज जड़ें निकलती हैं, पहली सिंचाई सबसे ज़रूरी है। उसे मत छोड़िए।"),
      ("anil", 4, "The guide lists crown root initiation at 15-20 days after sowing as one of the most critical "
                  "stages for water.")],
     ["sunita", "anil", "lakshman"]),
    ("priya", "te", ["rice"], 14, "వరిలో అగ్గి తెగులు వచ్చింది, ఏమి చేయాలి?",
     "ఆకుల మీద కన్ను ఆకారపు మచ్చలు కనిపిస్తున్నాయి. పొలం మొత్తం వ్యాపిస్తుందేమో అని భయంగా ఉంది.",
     [("murugan", 3, "Use less nitrogen for now and remove weeds from the bunds. Next season try a resistant "
                     "variety. Ask the agriculture officer before spraying anything.")],
     ["murugan", "lakshman"]),
    ("murugan", "ta", ["rice"], 20, "நாற்றங்காலுக்கு எவ்வளவு இடம் தேவை?",
     "ஒரு ஹெக்டேர் நடவுக்கு நாற்றங்கால் எவ்வளவு பரப்பில் போட வேண்டும்?",
     [("priya", 2, "TNAU guide says about 800 sq.m. of nursery for one hectare with the wet nursery method.")],
     ["priya", "anil"]),
    ("savitha", "kn", ["maize"], 26, "ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ ಸೈನಿಕ ಹುಳು ಕಾಣಿಸಿದೆ",
     "ಎಲೆಗಳ ಸುಳಿಯಲ್ಲಿ ಹುಳುಗಳು ಮತ್ತು ಹಿಕ್ಕೆ ಕಾಣುತ್ತಿದೆ. ಬೆಳೆ 25 ದಿನದ್ದು.",
     [("ramesh", 1, "ಇದು ಫಾಲ್ ಆರ್ಮಿವರ್ಮ್. ಮುಂದಿನ ಬಾರಿ ಕೊನೆಯ ಉಳುಮೆಯಲ್ಲಿ ಬೇವಿನ ಹಿಂಡಿ ಹಾಕಿ ಮತ್ತು ಬೀಜೋಪಚಾರ ಮಾಡಿ. "
                     "ಸುತ್ತ ಅಲಸಂದೆ ಅಥವಾ ಸೂರ್ಯಕಾಂತಿ ಗಡಿ ಬೆಳೆ ಹಾಕಿ."),
      ("anil", 5, "Check the field early in the morning, the larvae are easier to see then.")],
     ["ramesh", "anil", "lakshman", "priya"]),
    ("lakshman", "en", ["onion"], 31, "What spacing do you use for big onion?",
     "Planning to transplant Bellary Red next week on ridges. What spacing works for you?",
     [("anil", 2, "Ridges 45 cm apart and seedlings 10 cm apart on both sides of the ridge. That is also what the "
                  "TNAU guide recommends."),
      ("ramesh", 6, "Same here. Plant 45-day-old seedlings, not older.")],
     ["anil", "ramesh"]),
    ("sunita", "hi", ["potato"], 38, "आलू में पछेती झुलसा से कैसे बचें?",
     "पिछले साल ठंड और नमी में पूरी फसल झुलस गई थी। इस बार पहले से क्या करूं?",
     [("vikram", 3, "स्वस्थ बीज कंद चुनें और खेत से पुराने संक्रमित पौधे हटा दें। प्रतिरोधी किस्में जैसे कुफरी ज्योति लगाएं।")],
     ["vikram", "anil", "lakshman"]),
    ("anil", "en", ["maize"], 45, "Rust spots on maize leaves after the rains",
     "Small reddish-brown pustules on both sides of the leaves. Crop is 50 days old. How serious is this?",
     [("lakshman", 2, "That is common rust. The guide recommends kresoxim-methyl 44.3% SC at 1 ml per litre of "
                      "water. Follow the label and wear gloves and a mask when spraying.")],
     ["lakshman", "savitha", "ramesh"]),
    ("priya", "te", ["chilli"], 52, "మిరపలో ఆకు ముడత ఎక్కువగా ఉంది",
     "ఆకులు పైకి ముడుచుకుపోతున్నాయి. తామర పురుగులు ఉన్నాయి అనుకుంటున్నాను.",
     [("murugan", 4, "Check under the leaves with a lens for thrips. Blue sticky traps help to see how many there "
                     "are. Show a sample at the nearest KVK before choosing a spray.")],
     ["murugan"]),
    ("vikram", "hi", ["wheat"], 60, "गेहूं में खरपतवार नियंत्रण",
     "गुल्ली डंडा बहुत ज़्यादा है। कौन सा तरीका सही रहेगा?",
     [("sunita", 5, "समय पर निराई सबसे सुरक्षित है। दवा के लिए कृषि अधिकारी से सलाह लें और लेबल ज़रूर पढ़ें।")],
     ["sunita", "lakshman"]),
    ("murugan", "ta", ["groundnut"], 70, "நிலக்கடலையில் இலைப்புள்ளி நோய்",
     "இலைகளில் பழுப்பு நிற புள்ளிகள் உள்ளன. அறுவடைக்கு இன்னும் 40 நாட்கள் உள்ளன.",
     [("priya", 6, "Remove the worst leaves and avoid overhead irrigation in the evening. Ask the KVK which spray "
                   "is approved for your area.")],
     ["priya", "anil"]),
    ("ramesh", "kn", ["ragi"], 80, "ರಾಗಿ ಬಿತ್ತನೆಗೆ ಸರಿಯಾದ ಸಮಯ ಯಾವುದು?",
     "ಕೋಲಾರದಲ್ಲಿ ಮಳೆ ತಡವಾಗಿದೆ. ಈಗ ರಾಗಿ ಬಿತ್ತಬಹುದೇ?",
     [("savitha", 3, "ನಮ್ಮಲ್ಲಿ ಮಳೆ ಬಂದ ತಕ್ಷಣ ಬಿತ್ತಿದ್ದೇವೆ. ಕಡಿಮೆ ಅವಧಿಯ ತಳಿ ಆಯ್ಕೆ ಮಾಡಿ.")],
     ["savitha", "lakshman"]),
    ("lakshman", "en", ["sugarcane"], 96, "Sugarcane drip irrigation worth it?",
     "Thinking of moving 2 acres of sugarcane to drip. Anyone here using it? How much water did you save?",
     [("anil", 8, "I moved last year. Water use came down a lot and fertiliser through drip is easier. The setup "
                  "cost is high, check the subsidy at the agriculture office first."),
      ("vikram", 20, "Subsidy took three months for me, but it came through.")],
     ["anil", "vikram", "ramesh", "priya"]),
    ("sunita", "hi", ["tomato"], 110, "टमाटर को सहारा कब दें?",
     "हाइब्रिड टमाटर लगाए हैं। डंडे कब लगाने चाहिए?",
     [("vikram", 4, "रोपाई के लगभग 30 दिन बाद 1 से 1.5 मीटर ऊंचे डंडे लगा दें।")],
     ["vikram"]),
    ("savitha", "kn", ["onion"], 130, "ಈರುಳ್ಳಿ ಬೆಲೆ ಕೋಲಾರ ಮಾರುಕಟ್ಟೆಯಲ್ಲಿ",
     "ಈ ವಾರ ಮಾರಾಟ ಮಾಡಬೇಕೋ ಅಥವಾ ಸ್ವಲ್ಪ ಕಾಯಬೇಕೋ? ಆಪ್ ನಲ್ಲಿ ಮುನ್ಸೂಚನೆ ನೋಡಿದ್ದೇನೆ.",
     [("ramesh", 5, "ಮುನ್ಸೂಚನೆ ಒಂದು ಅಂದಾಜು ಮಾತ್ರ. ಸಂಗ್ರಹಣೆ ಚೆನ್ನಾಗಿದ್ದರೆ ಸ್ವಲ್ಪ ಕಾಯಬಹುದು.")],
     ["ramesh", "anil"]),
]


def log(msg: str) -> None:
    print(f"[seed-community] {msg}", flush=True)


def token(http: httpx.Client, mobile: str) -> dict:
    r = http.post("/auth/login", json={"identifier": mobile, "password": PASSWORD})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def accounts(http: httpx.Client) -> dict[str, dict]:
    auth = {}
    for key, (mobile, name, lang, district) in FARMERS.items():
        r = http.post("/auth/register", json={"mobile": mobile, "display_name": name, "language": lang,
                                              "password": PASSWORD})
        if r.status_code not in (201, 409):
            r.raise_for_status()
        auth[key] = token(http, mobile)
        for _ in range(30):  # the profile arrives with the identity.user.registered event
            if http.get("/profiles/me", headers=auth[key]).status_code == 200:
                break
            time.sleep(1)
        if district:
            http.patch("/profiles/me", headers=auth[key], json={"district_code": district})
    log(f"{len(auth)} demo farmer accounts")
    return auth


def existing_titles(http: httpx.Client, auth: dict) -> set[str]:
    titles, cursor = set(), None
    while True:
        r = http.get("/posts", headers=auth, params={"sort": "new", "limit": 100, **({"cursor": cursor} if cursor else {})})
        r.raise_for_status()
        page = r.json()
        titles |= {p["title"] for p in page["items"]}
        cursor = page.get("next_cursor")
        if not cursor:
            return titles


def backdate(moves: list[tuple[str, str, float]]) -> None:
    """Move created_at back: (table, id, hours ago). Through psql in the postgres container, development only."""
    sql = "".join(f"UPDATE {t} SET created_at = now() - interval '{h:.3f} hours', updated_at = now() - interval "
                  f"'{h:.3f} hours' WHERE id = '{i}';\n" for t, i, h in moves)
    db = subprocess.run([*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-Atc",
                         "SELECT datname FROM pg_database WHERE datname LIKE '%community%'"],
                        capture_output=True, text=True, check=True).stdout.split()[0]
    subprocess.run([*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-v", "ON_ERROR_STOP=1",
                    "-q"], input=sql, text=True, check=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000/api/v1")
    args = ap.parse_args()
    with httpx.Client(base_url=args.base, timeout=60) as http:
        auth = accounts(http)
        have = existing_titles(http, auth["anil"])
        moves: list[tuple[str, str, float]] = []
        made = 0
        for author, lang, crops, hours, title, body, answers, voters in POSTS:
            if title in have:
                continue
            r = http.post("/posts", headers=auth[author], json={"title": title, "body": body, "language": lang,
                                                                "crop_codes": crops})
            if r.status_code != 201:
                log(f"post refused ({r.status_code}): {title[:40]} {r.text[:200]}")
                continue
            pid = r.json()["post_id"]
            moves.append(("posts", pid, hours))
            for who, after, text in answers:
                c = http.post(f"/posts/{pid}/comments", headers=auth[who], json={"body": text})
                if c.status_code != 201:
                    log(f"answer refused ({c.status_code}): {c.text[:200]}")
                    continue
                cid = c.json()["comment_id"]
                moves.append(("comments", cid, max(hours - after, 0.2)))
                for v in voters[:2]:  # the first voters also find the answers useful
                    if v != who:
                        http.put("/votes", headers=auth[v], json={"target_type": "comment", "target_id": cid,
                                                                  "value": 1})
            for v in voters:
                if v != author:
                    http.put("/votes", headers=auth[v], json={"target_type": "post", "target_id": pid, "value": 1})
            made += 1
        if moves:
            backdate(moves)
        log(f"{made} new questions ({len(POSTS) - made} already there)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
