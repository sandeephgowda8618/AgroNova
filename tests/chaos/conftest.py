"""TS-08 failure injection against a running Compose stack (AGN-DOC-22 §9, AGN-DOC-19 §12).

Start the stack with the chaos override and seed it, then run:
  docker compose -f infrastructure/compose/docker-compose.yml -f infrastructure/compose/docker-compose.chaos.yml \
      --profile all up -d
  .venv/bin/python tools/seed_dev.py
  AGN_INFRA=1 .venv/bin/python -m pytest tests/chaos -p no:warnings
AGN_INFRA_DESTRUCTIVE=1 adds the partition-increase rehearsal, which permanently raises a topic's partition count
(reset with `docker compose down -v`). Without AGN_INFRA the suite is skipped, so the root test run stays offline.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import time
import uuid
from collections.abc import Iterator

import httpx
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE_DIR = ROOT / "infrastructure" / "compose"
COMPOSE = ["docker", "compose", "-f", str(COMPOSE_DIR / "docker-compose.yml"),
           "-f", str(COMPOSE_DIR / "docker-compose.chaos.yml"), "--profile", "all"]
BASE = os.environ.get("AGN_BASE_URL", "http://localhost:8000/api/v1")
TOXI = "http://127.0.0.1:8474"
# Bulk registrations go straight to identity (docker-compose.chaos.yml publishes it on loopback): the gateway's
# anonymous limit (BR-PLT-001, 30 per minute per IP) would refuse them, and it is not what these scenarios test.
IDENTITY = "http://127.0.0.1:8102/api/v1"
PORTS = {v["name"]: v["http_port"] for v in json.loads((ROOT / "contracts" / "services.json").read_text()).values()}
ADMIN = {"identifier": "admin@agronova.local", "password": "Krishi-control-2026"}
PASSWORD = "Krishi-chaos-test-2026"
QUESTION = "How do I manage early blight on tomato leaves?"  # answered from the seeded test corpus


def pytest_collection_modifyitems(config, items):
    # this hook sees every collected test, not only this folder's: mark the failure-injection suite alone
    here = pathlib.Path(__file__).parent
    items = [i for i in items if here in pathlib.Path(str(i.fspath)).parents]
    if os.environ.get("AGN_INFRA") != "1":
        skip = pytest.mark.skip(reason="needs the running stack: set AGN_INFRA=1 (see tests/chaos/conftest.py)")
        for item in items:
            item.add_marker(skip)
    elif os.environ.get("AGN_INFRA_DESTRUCTIVE") != "1":
        skip = pytest.mark.skip(reason="permanently changes the dev stack: set AGN_INFRA_DESTRUCTIVE=1")
        for item in items:
            if "destructive" in item.keywords:
                item.add_marker(skip)


# ------------------------------------------------------------------ Compose and containers
def dc(*args: str, check: bool = True, timeout: int = 300) -> str:
    out = subprocess.run([*COMPOSE, *args], capture_output=True, text=True, timeout=timeout)
    if check and out.returncode:
        raise AssertionError(f"docker compose {' '.join(args)} failed: {out.stderr[-2000:]}")
    return out.stdout


def container_python(service: str, code: str, timeout: int = 60) -> str:
    return dc("exec", "-T", service, "python", "-c", code, timeout=timeout)


def health(service: str) -> str:
    """Docker's health verdict for the service's (first) container: healthy, unhealthy, starting or missing."""
    ids = dc("ps", "-q", service, check=False).split()
    if not ids:
        return "missing"
    out = subprocess.run(["docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{else}}"
                          "{{.State.Status}}{{end}}", ids[0]], capture_output=True, text=True)
    return out.stdout.strip() or "missing"


def wait_for(predicate, timeout_s: float, interval_s: float = 1.0, what: str = "condition"):
    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval_s)
    raise AssertionError(f"timed out after {timeout_s:.0f} s waiting for {what} (last: {last!r})")


def wait_healthy(*services: str, timeout_s: float = 180) -> None:
    for s in services:
        wait_for(lambda s=s: health(s) == "healthy", timeout_s, 2, f"{s} healthy")


def ready_status(service: str) -> int:
    """GET /health/ready from inside the service's container."""
    code = (f"import urllib.request,urllib.error\ntry:\n print(urllib.request.urlopen('http://localhost:{PORTS[service]}"
            f"/health/ready',timeout=3).status)\nexcept urllib.error.HTTPError as e:\n print(e.code)")
    return int(container_python(service, code).strip())


def metric(in_service: str, name: str, **labels: str) -> float | None:
    """One sample from a service's /metrics, read inside its container (ports are not published)."""
    text = container_python(in_service, f"import urllib.request;print(urllib.request.urlopen("
                                        f"'http://localhost:{PORTS[in_service]}/metrics',timeout=3).read().decode())")
    for line in text.splitlines():
        if not line.startswith(name + "{") and line.split(" ")[0] != name:
            continue
        if all(f'{k}="{v}"' in line for k, v in labels.items()):
            return float(line.rsplit(" ", 1)[1])
    return None


def psql(db: str, sql: str) -> str:
    return dc("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-Atc", sql).strip()


def topic_end_offsets(topic: str) -> dict[int, int]:
    out = dc("exec", "-T", "kafka", "/opt/kafka/bin/kafka-get-offsets.sh", "--bootstrap-server", "localhost:9092",
             "--topic", topic, check=False)
    return {int(p): int(o) for _, p, o in (line.split(":") for line in out.split() if line.count(":") == 2)}


def group_lag(group: str) -> int:
    out = dc("exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server",
             "localhost:9092", "--describe", "--group", group, check=False)
    lag = 0
    for line in out.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 6 and cols[5].isdigit():
            lag += int(cols[5])
    return lag


# ------------------------------------------------------------------ toxiproxy
class Toxiproxy:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=TOXI, timeout=10)

    def enabled(self, proxy: str, on: bool) -> None:
        self.http.post(f"/proxies/{proxy}", json={"enabled": on}).raise_for_status()

    def latency(self, proxy: str, ms: int) -> None:
        self.http.post(f"/proxies/{proxy}/toxics", json={"name": f"{proxy}-latency", "type": "latency",
                                                          "stream": "downstream", "attributes": {"latency": ms}}
                       ).raise_for_status()

    def reset(self) -> None:
        self.http.post("/reset").raise_for_status()  # every proxy enabled, every toxic removed


@pytest.fixture(scope="session")
def toxi() -> Iterator[Toxiproxy]:
    t = Toxiproxy()
    try:
        t.http.get("/version").raise_for_status()
    except httpx.HTTPError:
        pytest.fail("toxiproxy is not running: start the stack with docker-compose.chaos.yml")
    t.reset()
    yield t
    t.reset()


# ------------------------------------------------------------------ API
class Api:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=BASE, timeout=60)

    def login(self, identifier: str, password: str) -> dict:
        r = self.http.post("/auth/login", json={"identifier": identifier, "password": password})
        r.raise_for_status()
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def register(self, direct: bool = False) -> tuple[str, dict]:
        mobile = f"+9197{uuid.uuid4().int % 10**8:08d}"
        url = f"{IDENTITY}/auth/register" if direct else "/auth/register"
        r = self.http.post(url, json={"mobile": mobile, "password": PASSWORD,
                                                   "display_name": "Chaos Farmer", "language": "en"})
        r.raise_for_status()
        return r.json()["user_id"], {"Authorization": f"Bearer {r.json()['access_token']}"}

    def has_profile(self, auth: dict) -> bool:
        return self.http.get("/profiles/me", headers=auth).status_code == 200

    def ask(self, auth: dict, text: str = QUESTION, timeout: float = 90) -> list[tuple[str, dict]]:
        """One assistant turn; the SSE stream as (event, data) pairs."""
        sid = self.http.post("/assistant/sessions", headers=auth, json={}).json()["session_id"]
        events, event = [], None
        with self.http.stream("POST", f"/assistant/sessions/{sid}/ask", json={"text": text}, timeout=timeout,
                              headers={**auth, "Accept": "text/event-stream"}) as r:
            assert r.status_code == 200, r.read()
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event:
                    events.append((event, json.loads(line[6:])))
        return events


@pytest.fixture(scope="session")
def api() -> Api:
    a = Api()
    try:
        a.login(**ADMIN)
    except httpx.HTTPError as exc:
        pytest.fail(f"the stack is not answering at {BASE}: {exc!r}")
    return a


@pytest.fixture(scope="session")
def farmer(api: Api) -> dict:
    _, auth = api.register()
    wait_for(lambda: api.has_profile(auth), 30, what="the new account's profile")
    return auth


@pytest.fixture(scope="session")
def admin(api: Api) -> dict:
    return api.login(**ADMIN)
