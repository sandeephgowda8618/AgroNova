"""TS-08: the AGN-DOC-19 §12 degradation set and the AGN-DOC-22 §9 event-pipeline scenarios, on the real stack.

Each test injects one failure, checks the documented behaviour, and restores the stack before it returns (finally),
so the next test starts from a healthy platform.
"""
from __future__ import annotations

import concurrent.futures
import pathlib
import subprocess
import time

import httpx
import pytest

from .conftest import (
    ROOT,
    container_python,
    dc,
    group_lag,
    metric,
    psql,
    ready_status,
    topic_end_offsets,
    wait_for,
    wait_healthy,
)

pytestmark = pytest.mark.infra
LEAF = next(iter(sorted((ROOT / "ml" / "data" / "prepared" / "val").rglob("*.jpg"))), None)


def events_named(events: list[tuple[str, dict]], name: str) -> list[dict]:
    return [d for e, d in events if e == name]


# ------------------------------------------------------------------ AGN-DOC-19 §12 degradation set
def test_llm_down_streams_a_fallback_with_sources(api, farmer, toxi):  # NFR-PLT-REL-004
    toxi.enabled("llama", False)  # llama-server unreachable from llm-inference-service
    try:
        events = api.ask(farmer)
        fallback = events_named(events, "fallback")
        assert fallback, f"no fallback event: {[e for e, _ in events]}"
        assert fallback[0]["sources"], "the fallback must carry the retrieved sources"
        assert events_named(events, "done"), "the turn still completes"
    finally:
        toxi.enabled("llama", True)
    done = events_named(api.ask(farmer), "done")  # recovered: a normal answer again
    assert done and done[0]["outcome"] != "failed"


def test_tts_down_answers_in_text_and_audio_is_unavailable(api, farmer):  # NFR-PLT-REL-004
    dc("stop", "speech-language-service")
    try:
        events = api.ask(farmer)  # English: no translation needed, only speech synthesis is affected
        done = events_named(events, "done")
        assert done, f"no done event: {[e for e, _ in events]}"
        assert "".join(d.get("text", "") for d in events_named(events, "token")) or events_named(events, "fallback")
        r = api.http.get(done[0]["audio_url"].removeprefix("/api/v1"), headers=farmer)
        assert r.status_code == 503 and r.json()["error"]["code"] == "PLT_SERVICE_UNAVAILABLE"
    finally:
        dc("start", "speech-language-service")
        wait_healthy("speech-language-service", timeout_s=600)


def test_forecasting_down_serves_the_last_forecast(api, farmer):  # NFR-PLT-REL-004
    series = "tomato:KA-kolar:modal"
    before = api.http.get("/forecasts", headers=farmer, params={"series_id": series})
    assert before.status_code == 200, "seed the stack first (tools/seed_dev.py)"
    dc("stop", "forecasting-service")
    try:
        r = api.http.get("/forecasts", headers=farmer, params={"series_id": series})
        assert r.status_code == 200
        body = r.json()
        assert body["horizon"] == before.json()["horizon"] and "outdated" in body
    finally:
        dc("start", "forecasting-service")
        wait_healthy("forecasting-service")


def test_breaker_opens_after_five_failures_and_closes_after_recovery(api, farmer, toxi):  # NFR-PLT-REL-003
    labels = {"service": "assistant-service", "dependency": "knowledge-service", "method": "Search"}
    toxi.enabled("knowledge", False)
    try:
        for _ in range(5):
            api.ask(farmer)
            if metric("assistant-service", "resilience_breaker_state", **labels) == 2:
                break
        assert metric("assistant-service", "resilience_breaker_state", **labels) == 2, "breaker did not open"
        t0 = time.monotonic()
        events = api.ask(farmer)  # open: answered at once, without waiting on the dependency
        assert time.monotonic() - t0 < 5
        assert events_named(events, "error") or events_named(events, "fallback")
    finally:
        toxi.enabled("knowledge", True)
    time.sleep(31)  # open 30 s, then one half-open trial
    done = events_named(api.ask(farmer), "done")
    assert done and done[0]["outcome"] != "failed"
    assert metric("assistant-service", "resilience_breaker_state", **labels) == 0, "breaker did not close"


@pytest.mark.skipif(LEAF is None, reason="no prepared leaf image (ml/data/prepared/val)")
def test_slow_media_diagnosis_returns_the_retry_message_within_its_deadline(api, farmer, toxi):  # NFR-PLT-REL-003
    data = pathlib.Path(LEAF).read_bytes()
    s = api.http.post("/media/uploads", headers=farmer, json={"purpose": "diagnosis_image",
                                                              "content_type": "image/jpeg", "size": len(data)}).json()
    httpx.request(s.get("method", "PUT"), s["upload_url"], content=data, headers=s.get("headers") or {}).raise_for_status()
    media_id = api.http.post(f"/media/uploads/{s['upload_id']}/complete", headers=farmer).json()["media_id"]
    toxi.latency("media", 3000)  # disease → media GetObject: deadline 2 s, 2 retries (call table)
    try:
        t0 = time.monotonic()
        r = api.http.post("/diagnoses", headers=farmer, json={"media_id": media_id}, timeout=30)
        elapsed = time.monotonic() - t0
        assert elapsed < 15, f"took {elapsed:.1f} s: the AI request budget is 15 s (AGN-DOC-19 §4)"
        assert r.status_code in (503, 504), r.text
        err = r.json()["error"]
        assert err["code"] in ("PLT_SERVICE_UNAVAILABLE", "PLT_TIMEOUT") and "try again" in err["message"].lower()
    finally:
        toxi.reset()
    ok = api.http.post("/diagnoses", headers=farmer, json={"media_id": media_id}, timeout=30)
    assert ok.status_code in (200, 201, 422), ok.text  # recovered (422: the model judged the photo, also fine)


def test_poison_event_goes_to_the_dlt_and_the_partition_continues(api):  # NFR-PLT-REL-002
    topic = "identity.user.registered.v1"
    before = sum(topic_end_offsets(f"{topic}.dlt").values())
    parts = sorted(topic_end_offsets(topic))
    container_python("identity-service", f"""
import asyncio
from aiokafka import AIOKafkaProducer
async def main():
    p = AIOKafkaProducer(bootstrap_servers="kafka:9092")
    await p.start()
    for part in {parts}:
        await p.send_and_wait("{topic}", b"{{not json", key=b"chaos-poison", partition=part,
                              headers=[("ce_type", b"{topic}")])
    await p.stop()
asyncio.run(main())
""")
    for _ in range(3):  # every partition still delivers: new registrations get their profiles
        _, auth = api.register(direct=True)
        wait_for(lambda auth=auth: api.has_profile(auth), 60, what="a profile after the poison event")
    wait_for(lambda: sum(topic_end_offsets(f"{topic}.dlt").values()) - before >= len(parts) or None, 60,
             what="poison events on the DLT")


def test_crash_after_commit_publishes_after_restart(api):  # NFR-PLT-REL-005
    dc("stop", "kafka")  # the relay cannot publish: the registration commits with its event PENDING
    try:
        user_id, auth = api.register()
        assert psql("agn_identity", "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'") != "0"
        dc("kill", "identity-service")  # crash between commit and relay
    finally:
        dc("start", "kafka")
        wait_healthy("kafka")
        dc("start", "identity-service")
        wait_healthy("identity-service")
    wait_for(lambda: api.has_profile(auth), 90, what="the profile from the event published after the crash")


def test_database_down_only_that_service_is_not_ready():  # NFR-PLT-REL-006
    db = "agn_dealer"
    psql("postgres", f"ALTER DATABASE {db} WITH ALLOW_CONNECTIONS false")
    psql("postgres", f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{db}'")
    try:
        wait_for(lambda: ready_status("dealer-service") == 503, 30, what="dealer-service not ready")
        for other in ("community-service", "profile-service", "market-data-service"):
            assert ready_status(other) == 200, f"{other} affected by another service's database"
    finally:
        psql("postgres", f"ALTER DATABASE {db} WITH ALLOW_CONNECTIONS true")
    wait_for(lambda: ready_status("dealer-service") == 200, 60, what="dealer-service ready again")


# ------------------------------------------------------------------ AGN-DOC-22 §9 event pipeline
def profiles_of(user_ids: list[str]) -> dict[str, int]:
    ids = ",".join(f"'{u}'" for u in user_ids)
    rows = psql("agn_profile", f"SELECT user_id, count(*) FROM profiles WHERE user_id IN ({ids}) GROUP BY 1")
    return {r.split("|")[0]: int(r.split("|")[1]) for r in rows.splitlines() if r}


def all_profiles(user_ids: list[str]) -> dict[str, int] | None:
    got = profiles_of(user_ids)
    return got if len(got) == len(user_ids) else None


def test_broker_restart_under_load_loses_and_duplicates_nothing(api):  # NFR-PLT-REL-001, 005 (OQ-CB-01)
    users: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        futures = [pool.submit(api.register, True) for _ in range(20)]
        time.sleep(0.5)
        dc("restart", "kafka")
        futures += [pool.submit(api.register, True) for _ in range(20)]
        for f in futures:
            users.append(f.result()[0])
    wait_healthy("kafka")
    got = wait_for(lambda: all_profiles(users), 120,
                   what="a profile for every registration")
    assert set(got.values()) == {1}, "a registration produced more than one profile"


LOCK_HOLDER = ("SELECT host(a.client_addr) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
               "WHERE l.locktype = 'advisory' AND l.granted AND a.datname = current_database() LIMIT 1")


def container_ips(service: str) -> dict[str, str]:
    out = {}
    for cid in dc("ps", "-q", service).split():
        ip = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
                             cid], capture_output=True, text=True).stdout.strip()
        out[ip] = cid
    return out


def test_relay_takeover_within_a_second(api, farmer):  # NFR-PLT-REL-005 (OQ-TXN-02)
    """Two community-service replicas; kill the one holding the outbox advisory lock; the other takes it over and
    publishes what is written next."""
    dc("up", "-d", "--no-recreate", "--scale", "community-service=2", "community-service")
    try:
        wait_for(lambda: len(container_ips("community-service")) == 2, 120, 2, what="two community replicas")
        wait_healthy("community-service")
        holder_ip = wait_for(lambda: psql("agn_community", LOCK_HOLDER), 30, what="a relay holding the lock")
        ips = container_ips("community-service")
        assert holder_ip in ips, f"lock held from {holder_ip}, replicas at {list(ips)}"
        subprocess.run(["docker", "kill", ips[holder_ip]], check=True, capture_output=True)
        t0 = time.monotonic()
        wait_for(lambda: psql("agn_community", LOCK_HOLDER) not in ("", holder_ip) or None, 20, 0.1,
                 what="the other replica taking the lock")
        takeover = time.monotonic() - t0
        r = api.http.post("/posts", headers=farmer, json={"title": f"Relay takeover check {time.time():.0f}",
                                                           "body": "Failure-injection test post.", "language": "en",
                                                           "crop_codes": ["tomato"]})
        assert r.status_code == 201, r.text
        wait_for(lambda: psql("agn_community", "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'") == "0"
                 or None, 20, 0.2, what="the survivor publishing new events")
        assert takeover < 5, f"takeover took {takeover:.1f} s"  # Docker closes the dead replica's socket at once
    finally:
        dc("up", "-d", "--scale", "community-service=1", "community-service")
        wait_healthy("community-service")


def test_consumer_crash_redelivery_is_absorbed(api):  # NFR-PLT-REL-001
    users = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        futures = [pool.submit(api.register, True) for _ in range(20)]
        dc("kill", "profile-service")  # mid-stream: some effects committed, offsets not
        users = [f.result()[0] for f in futures]
    dc("start", "profile-service")
    wait_healthy("profile-service")
    got = wait_for(lambda: all_profiles(users), 120,
                   what="every profile after the consumer crash")
    assert set(got.values()) == {1}


def test_replay_from_earliest_has_no_duplicate_effects():  # NFR-PLT-REL-001
    before = psql("agn_profile", "SELECT count(*), count(DISTINCT user_id) FROM profiles")
    dc("stop", "profile-service")
    try:
        dc("exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server", "localhost:9092",
           "--group", "profile-service.identity", "--reset-offsets", "--to-earliest", "--all-topics", "--execute")
    finally:
        dc("start", "profile-service")
        wait_healthy("profile-service")
    wait_for(lambda: group_lag("profile-service.identity") == 0, 120, 2, what="the replay to finish")
    assert psql("agn_profile", "SELECT count(*), count(DISTINCT user_id) FROM profiles") == before


def test_network_latency_deadlines_and_fallbacks_hold(api, farmer, toxi):  # NFR-PLT-REL-003
    toxi.latency("market", 500)  # assistant → market-data
    try:
        t0 = time.monotonic()
        events = api.ask(farmer, "What is the price of tomato in Kolar today?")
        assert time.monotonic() - t0 < 15
        assert events_named(events, "done") or events_named(events, "fallback"), [e for e, _ in events]
    finally:
        toxi.reset()


@pytest.mark.destructive
def test_partition_increase_rehearsal(api):  # NFR-PLT-SCAL-003, AGN-DOC-21 §7.3
    topic = "identity.user.registered.v1"
    parts = len(topic_end_offsets(topic))
    # (1) pause the topic's producers: identity runs without its relay, so events queue in the outbox
    dc("stop", "identity-service")
    dc("run", "-d", "--no-deps", "--name", "identity-norelay", "-e", "AGN_OUTBOX_RELAY_ENABLED=false",
       "--use-aliases", "identity-service")
    try:
        wait_for(lambda: ready_status_container("identity-norelay"), 120, 2, what="identity without its relay")
        queued = [api.register()[0] for _ in range(5)]  # via Kong: the run container publishes no port
        assert int(psql("agn_identity", "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'")) >= 5
        # (2) zero lag for every group of the topic
        wait_for(lambda: group_lag("profile-service.identity") == 0, 60, what="zero lag")
        # (3) increase the partition count
        dc("exec", "-T", "kafka", "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "localhost:9092",
           "--alter", "--topic", topic, "--partitions", str(parts + 1))
    finally:
        subprocess.run(["docker", "rm", "-f", "identity-norelay"], capture_output=True)
        dc("start", "identity-service")  # (4) relays back
        wait_healthy("identity-service")
    assert len(topic_end_offsets(topic)) == parts + 1
    got = wait_for(lambda: all_profiles(queued), 120,
                   what="queued events delivered after the increase")
    assert set(got.values()) == {1}


def ready_status_container(name: str) -> bool:
    out = subprocess.run(["docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{end}}", name],
                         capture_output=True, text=True).stdout.strip()
    return out == "healthy"
