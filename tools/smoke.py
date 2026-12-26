"""Platform smoke test (AGN-DOC-21 §10.2): one real request per core service through the gateway, on a fresh stack.

    python tools/smoke.py [--base http://localhost:8000/api/v1] [--wait 300]

Registers a throwaway farmer, signs in, waits for the profile the registration event creates, then reads and writes
through profile, market-data, community and dealer services. Exit status 1 on the first failure. The AI services
need the model store, which a CI runner does not have, so they are covered by the nightly and live suites instead.
"""
from __future__ import annotations

import argparse
import sys
import time
import uuid

import httpx


def wait_ready(http: httpx.Client, seconds: int) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if http.get("/catalogue/crops").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit("gateway or profile-service not ready")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000/api/v1")
    ap.add_argument("--wait", type=int, default=300)
    args = ap.parse_args()
    with httpx.Client(base_url=args.base, timeout=30) as http:
        wait_ready(http, args.wait)
        mobile = f"+9197{uuid.uuid4().int % 10**8:08d}"
        password = f"Smoke-{uuid.uuid4().hex[:12]}"
        steps = []

        def check(name: str, r: httpx.Response, *ok: int) -> httpx.Response:
            if r.status_code not in (ok or (200,)):
                raise SystemExit(f"FAIL {name}: {r.status_code} {r.text[:300]}")
            steps.append(name)
            return r

        check("identity: register", http.post("/auth/register", json={
            "mobile": mobile, "display_name": "Smoke Test", "language": "en", "password": password}), 201)
        tok = check("identity: login", http.post("/auth/login", json={"identifier": mobile, "password": password}))
        auth = {"Authorization": f"Bearer {tok.json()['access_token']}"}
        for _ in range(30):  # the profile arrives with identity.user.registered (Kafka, outbox)
            if http.get("/profiles/me", headers=auth).status_code == 200:
                break
            time.sleep(2)
        check("profile: created by event", http.get("/profiles/me", headers=auth))
        check("profile: update", http.patch("/profiles/me", headers=auth, json={"district_code": "KA-KLR"}))
        check("market-data: markets", http.get("/markets", headers=auth))
        post = check("community: post", http.post("/posts", headers=auth, json={
            "title": "Smoke test question about tomato", "body": "Created and removed by tools/smoke.py.",
            "language": "en", "crop_codes": ["tomato"]}), 201)
        check("community: feed", http.get("/posts", headers=auth, params={"sort": "new"}))
        check("community: delete", http.delete(f"/posts/{post.json()['post_id']}", headers=auth), 204)
        check("dealer: search", http.get("/dealers/search", headers=auth, params={"district": "KA-KLR"}))
        check("identity: delete account", http.request("DELETE", "/users/me", headers=auth, json={"password": password}),
              202)
    print("\n".join(f"ok   {s}" for s in steps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
