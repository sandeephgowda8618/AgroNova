"""BR-DIS-001 … 005, FR-DIS-001 … 011, AGN-DOC-16 §2–§11: quality checks, gate, decision rule, sync and queued
paths, guidance, feedback and consent, promotion gate and rollback, gRPC contract."""
import io
import json
import uuid

import numpy as np
import pytest
from agn_common.db import run_tx
from app import vision
from app.service import MODEL
from PIL import Image, ImageFilter

TOMATO = ["TOMATO__BACTERIAL_SPOT", "TOMATO__EARLY_BLIGHT", "TOMATO__LATE_BLIGHT", "TOMATO__LEAF_MOLD",
          "TOMATO__SEPTORIA_LEAF_SPOT", "TOMATO__YELLOW_LEAF_CURL_VIRUS", "TOMATO__HEALTHY"]
CLASSES = TOMATO + ["MAIZE__COMMON_RUST", "MAIZE__NORTHERN_LEAF_BLIGHT", "MAIZE__HEALTHY"]
THRESHOLDS = {"top1_min": 0.60, "margin_min": 0.15}
RNG = np.random.default_rng(3)


def uid() -> str:
    return str(uuid.uuid4())


def leaf(size=(800, 600), brightness=120, fmt="JPEG", blur=0) -> bytes:
    """Leaf-like texture: smooth blobs plus fine detail (sharp unless blurred) at a chosen mean brightness."""
    import cv2
    w, h = size
    blobs = cv2.resize(RNG.normal(0, 1, (h // 60 + 2, w // 60 + 2)), (w, h), interpolation=cv2.INTER_CUBIC)
    spread = 1.0 if brightness < 230 else 0.3
    g = (blobs * 30 + RNG.normal(0, 18, (h, w))) * spread
    base = g[..., None] + np.array([brightness - 25, brightness + 15, brightness - 35])
    im = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    out = io.BytesIO()
    im.save(out, fmt)
    return out.getvalue()


class FakeClassifier:
    def __init__(self, probs):
        self.card = vision.Card("1.0.0", CLASSES, 1.0, THRESHOLDS)
        self.probs = np.asarray(probs, float)

    def probabilities(self, im):
        return self.probs


class FakeGate:
    def __init__(self, score):
        self.value = score

    def score(self, im):
        return self.value


def probs(**kw) -> list[float]:
    p = np.full(len(CLASSES), 0.0)
    for k, v in kw.items():
        p[CLASSES.index(k)] = v
    rest = (1 - p.sum()) / max((p == 0).sum(), 1)
    return [x if x else rest for x in p]


def setup(client, classifier=None, gate=1.0):
    d = client.app_state.disease
    d.models.classifier = classifier
    d.models.active_version = "1.0.0" if classifier else None
    d.models._gate = FakeGate(gate)
    client.app_state.media = {}

    async def get_image(mid):
        return client.app_state.media[mid]

    async def search(query, disease_code, crop_ids, top_k):
        return [{"chunk_id": uid(), "document_id": uid(), "text": "Remove infected leaves. Spray mancozeb 2.5 g per litre.",
                 "title": "Tomato IPM", "publisher": "TNAU", "section": "Early blight", "language": "en",
                 "rerank_score": 0.91, "query": query, "filter": disease_code or crop_ids}]

    async def translate(text, source, target):
        return f"[{target}] {text}"
    d.get_image, d.search, d.translate = get_image, search, translate
    return d


def upload(client, data) -> str:
    mid = uid()
    client.app_state.media[mid] = data
    return mid


def tx(client, fn):
    async def go():
        async with client.app_state.sessionmaker() as s:
            return await run_tx(s, lambda: fn(s))
    return client.portal.call(go)


# ------------------------------------------------------------------ pure rules
def test_quality_checks_in_order_and_blur_scale_invariance():  # BR-DIS-002, FR-DIS-002
    def q(data):
        return vision.quality(vision.decode(data, 10 * 1024 * 1024))[0]
    assert q(leaf()) is None
    assert q(leaf(size=(200, 300))) == "TOO_SMALL"
    assert q(leaf(brightness=20)) == "TOO_DARK"
    assert q(leaf(brightness=250)) == "TOO_BRIGHT"
    assert q(leaf(blur=6)) == "BLURRED"
    assert q(leaf(size=(200, 300), brightness=20)) == "TOO_SMALL"  # only the first failure is reported
    img = Image.open(io.BytesIO(leaf(size=(2000, 1500)))).filter(ImageFilter.GaussianBlur(2))
    small = img.resize((640, 480), Image.BILINEAR)
    a, b = vision.quality(img)[1]["laplacian_var"], vision.quality(small)[1]["laplacian_var"]
    assert max(a, b) / min(a, b) < 3  # measured on a 512 px copy, not the raw resolution
    with pytest.raises(vision.UnsupportedImage):
        vision.decode(leaf(fmt="GIF"), 10 * 1024 * 1024)


def test_decision_rule():  # BR-DIS-003
    def decide(p, hint=None, gate=1.0):
        return vision.decide(np.array(p), CLASSES, THRESHOLDS, hint, gate)
    assert decide(probs(TOMATO__EARLY_BLIGHT=0.9))[0] == "DIAGNOSED"
    assert decide(probs(TOMATO__HEALTHY=0.8))[0] == "HEALTHY"
    assert decide(probs(TOMATO__EARLY_BLIGHT=0.55))[0] == "UNSURE"  # top-1 < 0.60
    assert decide(probs(TOMATO__EARLY_BLIGHT=0.60, TOMATO__LATE_BLIGHT=0.45 - 1e-9))[0] == "DIAGNOSED"
    assert decide(probs(TOMATO__EARLY_BLIGHT=0.60, TOMATO__LATE_BLIGHT=0.46))[0] == "UNSURE"  # margin < 0.15
    state, top3 = decide(probs(MAIZE__COMMON_RUST=0.5, TOMATO__EARLY_BLIGHT=0.3), hint="tomato")
    assert top3[0][0] == "TOMATO__EARLY_BLIGHT" and top3[0][1] > 0.5 and len(top3) == 3  # renormalised to tomato
    assert decide(probs(TOMATO__EARLY_BLIGHT=0.9), gate=0.4) == ("REJECTED", [])


# ------------------------------------------------------------------ API-08-001 sync path
def test_sync_diagnosis_with_translated_guidance(client, keys, db):  # FR-DIS-001, FR-DIS-004, FR-DIS-005, FR-DIS-006, SD-03
    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.86, TOMATO__SEPTORIA_LEAF_SPOT=0.06)))
    user = uid()
    r = client.post("/api/v1/diagnoses", headers=keys.headers(user), params={"language": "kn"},
                    json={"media_id": upload(client, leaf()), "crop_hint": "tomato"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "diagnosed" and body["top_class"] == "TOMATO__EARLY_BLIGHT"
    assert [t["class_code"] for t in body["top3"]][0] == "TOMATO__EARLY_BLIGHT" and len(body["top3"]) == 3
    assert body["top3"][0]["name"] == "ಟೊಮೆಟೊ ಮುಂಚಿನ ಎಲೆ ಅಂಗಮಾರಿ"
    g = body["guidance"]["passages"][0]
    assert g["text"].startswith("[kn] ") and g["filter"] == "TOMATO__EARLY_BLIGHT" and g["publisher"] == "TNAU"
    assert body["quality"]["leaf_score"] == 1.0
    # the sync path publishes no completion event (the farmer is looking at the result)
    assert db.execute("SELECT count(*) FROM outbox_events WHERE event_type = 'disease.diagnosis.completed.v1'"
                      ).fetchone()[0] == 0


def test_sync_refusals_are_recorded(client, keys, db):  # BR-DIS-001/002/003, FR-DIS-002, FR-DIS-003
    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.9)))
    h = keys.headers(uid())
    dark = client.post("/api/v1/diagnoses", headers=h, json={"media_id": upload(client, leaf(brightness=20))})
    err = dark.json()["error"]
    assert dark.status_code == 422 and err["code"] == "DIS_POOR_QUALITY" and err["details"][0]["reason"] == "TOO_DARK"
    assert "daylight" in err["details"][0]["tip"]
    status = db.execute("SELECT status, rejection_reason FROM diagnoses WHERE id = %s",
                        (err["details"][0]["diagnosis_id"],)).fetchone()
    assert status == ("REJECTED", "TOO_DARK")
    gif = client.post("/api/v1/diagnoses", headers=h, json={"media_id": upload(client, leaf(fmt="GIF"))})
    assert gif.status_code == 415 and gif.json()["error"]["code"] == "DIS_UNSUPPORTED_IMAGE"
    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.9)), gate=0.2)
    cat = client.post("/api/v1/diagnoses", headers=h, json={"media_id": upload(client, leaf())})
    assert cat.status_code == 422 and cat.json()["error"]["code"] == "DIS_NOT_A_LEAF"
    setup(client, None)
    down = client.post("/api/v1/diagnoses", headers=h, json={"media_id": upload(client, leaf())})
    assert down.status_code == 503


def test_unsure_offers_expert_route(client, keys):  # FR-DIS-005
    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.48, TOMATO__LATE_BLIGHT=0.40)))
    body = client.post("/api/v1/diagnoses", headers=keys.headers(uid()),
                       json={"media_id": upload(client, leaf())}).json()
    assert body["status"] == "unsure" and body["ask_expert"] is True and "guidance" not in body


# ------------------------------------------------------------------ queued path (SD-04)
def test_queued_path_completes_and_notifies(client, keys, db):  # FR-DIS-010
    d = setup(client, FakeClassifier(probs(TOMATO__HEALTHY=0.92)))
    d.inflight = d.s.max_inflight
    user = uid()
    r = client.post("/api/v1/diagnoses", headers=keys.headers(user), json={"media_id": upload(client, leaf())})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    did = r.json()["diagnosis_id"]
    req = db.execute("SELECT payload FROM outbox_events WHERE event_type = 'disease.diagnosis.requested.v1'").fetchone()[0]
    assert req["data"]["diagnosis_id"] == did
    d.inflight = 0
    tx(client, lambda s: d.process(s, did, notify=True))
    tx(client, lambda s: d.process(s, did, notify=True))  # duplicate delivery: no second result
    done = [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = "
                                             "'disease.diagnosis.completed.v1'")]
    assert len(done) == 1 and done[0]["outcome"] == "healthy" and done[0]["model_version"] == "leaf-classifier@1.0.0"
    got = client.get(f"/api/v1/diagnoses/{did}", headers=keys.headers(user)).json()
    assert got["status"] == "healthy" and got["guidance"]["passages"][0]["filter"] == ["tomato"]  # prevention
    assert client.get(f"/api/v1/diagnoses/{did}", headers=keys.headers(uid())).status_code == 404
    db.execute("UPDATE diagnoses SET status = 'QUEUED', created_at = now() - interval '6 minutes' WHERE id = %s", (did,))
    assert tx(client, lambda s: d.recover(s)) == [did]  # Q-DIS-002


# ------------------------------------------------------------------ feedback, consent, deletion
def test_labels_consent_export_and_deletion(client, keys, db):  # FR-DIS-009, BR-DIS-004, Q-DIS-005, FR-DIS-007
    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.9)))
    db.execute("INSERT INTO model_versions (id, model_name, version, status, mlflow_run_id, metrics, thresholds, licence, "
               "checksum) VALUES (%s, 'leaf-classifier', '1.0.0', 'ACTIVE', 'r1', '{}', '{}', 'Apache-2.0', 'x')", (uid(),))
    farmer, other, expert = uid(), uid(), uid()
    did = client.post("/api/v1/diagnoses", headers=keys.headers(farmer),
                      json={"media_id": upload(client, leaf())}).json()["diagnosis_id"]
    own = client.post(f"/api/v1/diagnoses/{did}/labels", headers=keys.headers(farmer),
                      json={"class_code": "TOMATO__LATE_BLIGHT"})
    assert own.status_code == 201 and own.json()["labeller_role"] == "farmer"
    assert client.post(f"/api/v1/diagnoses/{did}/labels", headers=keys.headers(other),
                       json={"class_code": "TOMATO__LATE_BLIGHT"}).status_code == 404  # invisible (AGN-DOC-20 §5.2)
    assert client.post(f"/api/v1/diagnoses/{did}/labels", headers=keys.headers(expert, roles=["expert"]),
                       json={"class_code": "TOMATO__LATE_BLIGHT", "note": "water-soaked lesions"}).status_code == 201
    assert client.post(f"/api/v1/diagnoses/{did}/labels", headers=keys.headers(farmer),
                       json={"class_code": "BANANA__SIGATOKA"}).status_code == 422
    admin = keys.headers(uid(), roles=["admin"])
    assert client.get("/api/v1/admin/disease-models/training-export", headers=admin).json()["items"] == []  # no consent
    client.put("/api/v1/diagnoses/training-consent", headers=keys.headers(farmer), json={"consented": True})
    items = client.get("/api/v1/admin/disease-models/training-export", headers=admin).json()["items"]
    assert len(items) == 1 and items[0]["class_code"] == "TOMATO__LATE_BLIGHT"  # expert labels only
    history = client.get("/api/v1/diagnoses", headers=keys.headers(farmer)).json()["items"]
    assert [h["diagnosis_id"] for h in history] == [did]
    # FR-DIS-007: image, result, confidence, model version and date
    assert all(history[0][k] for k in ("media_id", "top_class", "confidence", "model_version", "created_at"))
    assert client.delete(f"/api/v1/diagnoses/{did}", headers=keys.headers(farmer)).status_code == 204
    assert db.execute("SELECT count(*) FROM labels").fetchone()[0] == 0


# ------------------------------------------------------------------ promotion and rollback (BR-DIS-005)
def card(store, version, f1=0.95, ece=0.03, p95=420.0, field=None, licence="CC-BY-SA-3.0 (PlantVillage)"):
    d = store / MODEL / version
    d.mkdir(parents=True)
    metrics = {"test_macro_f1": f1, "ece": ece, "p95_latency_ms": p95}
    if field is not None:
        metrics["field_macro_f1"] = field
    (d / "card.json").write_text(json.dumps({"version": version, "classes": CLASSES, "temperature": 1.3,
                                             "thresholds": THRESHOLDS, "metrics": metrics, "licence": licence,
                                             "checksum": "ab" * 32, "run_id": "run-" + version}))


def test_promotion_gate_and_rollback(client, keys, db, tmp_path, monkeypatch):  # BR-DIS-005, FR-DIS-011
    d = setup(client)
    monkeypatch.setattr(d.models, "load", lambda v: setattr(d.models, "active_version", v))
    store = tmp_path / "models"
    card(store, "1.0.0", f1=0.85)
    card(store, "1.1.0", f1=0.93, field=0.70)
    card(store, "1.2.0", f1=0.92, field=0.72)
    card(store, "1.3.0", f1=0.95, field=0.68)
    tx(client, lambda s: d.sync_versions(s))
    admin = keys.headers(uid(), roles=["admin"])
    listed = client.get("/api/v1/admin/disease-models", headers=admin).json()["items"]
    assert {m["version"]: m["status"] for m in listed} == dict.fromkeys(["1.0.0", "1.1.0", "1.2.0", "1.3.0"], "candidate")
    bad = client.post("/api/v1/admin/disease-models/1.0.0/promote", headers=admin)
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "DIS_PROMOTION_REFUSED"
    assert bad.json()["error"]["details"] == [{"field": "test_macro_f1", "reason": "BELOW_0.90"}]
    ok = client.post("/api/v1/admin/disease-models/1.1.0/promote", headers=admin)
    assert ok.status_code == 200 and ok.json()["previous_version"] is None and d.models.active_version == "1.1.0"
    lower = client.post("/api/v1/admin/disease-models/1.2.0/promote", headers=admin)
    assert {x["reason"] for x in lower.json()["error"]["details"]} == {"BELOW_CURRENT"}
    worse_field = client.post("/api/v1/admin/disease-models/1.3.0/promote", headers=admin)
    assert worse_field.json()["error"]["details"] == [{"field": "field_macro_f1",
                                                       "reason": "MORE_THAN_1_POINT_BELOW_CURRENT"}]
    db.execute("UPDATE model_versions SET metrics = metrics || '{\"field_macro_f1\": 0.695}' WHERE version = '1.3.0'")
    assert client.post("/api/v1/admin/disease-models/1.3.0/promote", headers=admin).status_code == 200
    back = client.post("/api/v1/admin/disease-models/rollback", headers=admin)
    assert back.json() == {"version": "1.1.0", "status": "active", "previous_version": "1.3.0"}
    assert d.models.active_version == "1.1.0"
    assert client.post("/api/v1/admin/disease-models/rollback", headers=admin).status_code == 409  # none left
    events = [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = "
                                               "'disease.model.promoted.v1' ORDER BY seq")]
    assert [(e["version"], e["action"]) for e in events] == [("1.1.0", "promote"), ("1.3.0", "promote"),
                                                             ("1.1.0", "rollback")]
    assert client.get("/api/v1/admin/disease-models", headers=keys.headers(uid())).status_code == 403


# ------------------------------------------------------------------ gRPC (assistant tools)
async def test_grpc_contract(client, keys):
    from agn_common.db import make_engine, make_sessionmaker
    from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
    from agn_proto.agronova.disease.v1 import disease_pb2 as pb
    from agn_proto.agronova.disease.v1 import disease_pb2_grpc as pbg
    from app.grpc_api import DiseaseServicer
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.9)))
    user = uid()
    did = client.post("/api/v1/diagnoses", headers=keys.headers(user),
                      json={"media_id": upload(client, leaf())}).json()["diagnosis_id"]
    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("disease-service", "assistant-service", "community-service")}
    server = grpc_server(ServiceIdentity("disease-service", key, pubs))
    engine = make_engine(client.app_state.settings.database_url)

    class _App:
        class state:
            disease = client.app_state.disease
            sessionmaker = make_sessionmaker(engine)
    pbg.add_DiseaseServicer_to_server(DiseaseServicer(_App), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        assistant = ServiceClient(ServiceIdentity("assistant-service", key, pubs), "disease-service",
                                  f"127.0.0.1:{port}", pbg.DiseaseStub)
        listed = await assistant.call("ListDiagnoses", pb.ListDiagnosesRequest(user_id=user, limit=5))
        assert [x.id for x in listed.diagnoses] == [did] and listed.diagnoses[0].crop == "tomato"
        one = await assistant.call("GetDiagnosis", pb.GetDiagnosisRequest(diagnosis_id=did))
        assert one.outcome == "diagnosed" and one.top_class == "TOMATO__EARLY_BLIGHT"
        with pytest.raises(RuntimeError, match="not in the call table"):
            ServiceClient(ServiceIdentity("community-service", key, pubs), "disease-service", f"127.0.0.1:{port}",
                          pbg.DiseaseStub)
        await assistant.close()
    finally:
        await server.stop(0)
        await engine.dispose()


def test_spoken_guidance_by_part(client, keys):  # API-08-004, FR-VOX-004; AGN-DOC-15 §8 one chunk at a time (RC-035)
    d = setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.86, TOMATO__SEPTORIA_LEAF_SPOT=0.06)))
    calls = []

    async def synthesize(text, language, part=0):
        calls.append((language, part))
        return {"media_id": uid(), "duration_s": 1.4, "model_version": "indic-parler-tts@1.0.0+int8",
                "part": part, "parts": 2, "text": f"chunk {part}"}
    d.synthesize = synthesize
    user = uid()
    did = client.post("/api/v1/diagnoses", headers=keys.headers(user), params={"language": "kn"},
                      json={"media_id": upload(client, leaf()), "crop_hint": "tomato"}).json()["diagnosis_id"]
    first = client.get(f"/api/v1/diagnoses/{did}/guidance/audio", headers=keys.headers(user), params={"language": "kn"})
    assert first.status_code == 200 and (first.json()["part"], first.json()["parts"]) == (0, 2)
    second = client.get(f"/api/v1/diagnoses/{did}/guidance/audio", headers=keys.headers(user),
                        params={"language": "kn", "part": 1}).json()
    # part 0 was already started when the diagnosis returned (RC-041 prefetch), then asked for by the player
    assert second["part"] == 1 and sorted(calls) == [("kn", 0), ("kn", 0), ("kn", 1)]
    assert client.get(f"/api/v1/diagnoses/{did}/guidance/audio", headers=keys.headers(uid())).status_code == 404


def test_guidance_is_kept_per_class_and_language_and_warmed(client, keys, db):  # RC-041
    d = setup(client, FakeClassifier(probs(TOMATO__EARLY_BLIGHT=0.86, TOMATO__SEPTORIA_LEAF_SPOT=0.06)))
    searched, translated = [], []
    search, translate = d.search, d.translate

    async def counting_search(*a, **k):
        searched.append(a)
        return await search(*a, **k)

    async def counting_translate(*a):
        translated.append(a)
        return await translate(*a)
    d.search, d.translate = counting_search, counting_translate
    for _ in range(2):  # two farmers, same disease, same language: retrieval and translation run once
        r = client.post("/api/v1/diagnoses", headers=keys.headers(uid()), params={"language": "hi"},
                        json={"media_id": upload(client, leaf()), "crop_hint": "tomato"})
        assert r.status_code == 201 and r.json()["guidance"]["passages"][0]["text"].startswith("[hi] ")
    assert len(searched) == 1 and len(translated) == 1
    # a translation failure is shown with its notice but never kept
    async def down(*a):
        from agn_common.errors import AgnError
        raise AgnError("PLT_SERVICE_UNAVAILABLE")
    d.translate = down
    r = client.post("/api/v1/diagnoses", headers=keys.headers(uid()), params={"language": "ta"},
                    json={"media_id": upload(client, leaf()), "crop_hint": "tomato"}).json()
    assert r["guidance"]["notice"] == "translation_unavailable"
    d.translate = counting_translate
    n = client.portal.call(d.warm_guidance, client.app_state.sessionmaker, ("ta",))
    classes = db.execute("SELECT count(*) FROM disease_classes").fetchone()[0]
    assert n == classes and len(searched) == 2 + classes  # the failed ta call and every class in ta
