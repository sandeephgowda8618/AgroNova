"""TC-IDN-004/005 and NFR-PLT-SEC-008 for profile-service, with identity events applied through the real consumer path."""
import uuid

from agn_common.consumer import process_envelope
from agn_common.events import make_envelope
from app.main import handlers


def deliver(client, event_type, data):
    env = make_envelope(event_type, "identity-service", data["user_id"], data)

    async def run():
        return await process_envelope(client.app_state.sessionmaker, env, handlers(client.app_state.profiles)[event_type])

    return client.portal.call(run), env


def registered(client, roles=("farmer",), name="Lakshmi"):
    uid = str(uuid.uuid4())
    deliver(client, "identity.user.registered.v1", {
        "user_id": uid, "roles": list(roles), "status": "active", "language": "kn", "identity_version": 1,
        "registered_at": "2026-12-21T00:00:00Z", "display_name": name})
    return uid


def test_registration_event_creates_profile_once(client, keys):
    uid = str(uuid.uuid4())
    data = {"user_id": uid, "roles": ["farmer"], "status": "active", "language": "kn", "identity_version": 1,
            "registered_at": "2026-12-21T00:00:00Z", "display_name": "Lakshmi"}
    first, env = deliver(client, "identity.user.registered.v1", data)

    async def again():
        return await process_envelope(client.app_state.sessionmaker, env,
                                      handlers(client.app_state.profiles)["identity.user.registered.v1"])

    assert first is True and client.portal.call(again) is False  # duplicate delivery ignored
    me = client.get("/api/v1/profiles/me", headers=keys.headers(uid))
    assert me.status_code == 200
    assert me.json()["display_name"] == "Lakshmi" and me.json()["language"] == "kn" and me.json()["roles"] == ["farmer"]
    assert me.headers["etag"] == 'W/"1"'


def test_update_profile_validates_catalogue_and_emits_event(client, keys, db):  # TC-IDN-004
    uid = registered(client)
    h = keys.headers(uid)
    bad = client.patch("/api/v1/profiles/me", json={"crop_codes": ["tomato", "durian"]}, headers=h)
    assert bad.status_code == 422 and "NOT_IN_CATALOGUE:durian" in bad.text
    bad_d = client.patch("/api/v1/profiles/me", json={"district_code": "XX-NOPE"}, headers=h)
    assert bad_d.status_code == 422
    r = client.patch("/api/v1/profiles/me", headers={**h, "If-Match": 'W/"1"'}, json={
        "crop_codes": ["tomato", "ragi", "tomato"], "district_code": "KA-KLR", "language": "en",
        "location": {"lat": 13.14, "lon": 78.13}, "land_size_acres": 2.5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["crop_codes"] == ["ragi", "tomato"] and body["state_code"] == "KA" and body["version"] == 2
    assert round(body["location"]["lat"], 2) == 13.14
    stale = client.patch("/api/v1/profiles/me", headers={**h, "If-Match": 'W/"1"'}, json={"land_size_acres": 3})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PLT_CONFLICT"
    evt = db.execute("SELECT payload FROM outbox_events WHERE event_type = 'profile.profile.updated.v1'").fetchone()[0]
    assert evt["data"] == {"user_id": uid, "profile_version": 2, "language": "en", "state_code": "KA",
                           "district_code": "KA-KLR", "crop_ids": ["ragi", "tomato"], "expertise_crop_ids": []}
    # the cached copy was invalidated: GET shows the new language (FR-IDN-005)
    assert client.get("/api/v1/profiles/me", headers=h).json()["language"] == "en"


def test_public_profile_hides_exact_location_unless_opted_in(client, keys):  # NFR-PLT-SEC-008
    uid = registered(client)
    h = keys.headers(uid)
    client.patch("/api/v1/profiles/me", headers=h, json={"district_code": "KA-MDY", "location": {"lat": 12.5, "lon": 76.9},
                                                         "crop_codes": ["rice"], "land_size_acres": 4})
    other = keys.headers()
    pub = client.get(f"/api/v1/profiles/{uid}", headers={**other, "Accept-Language": "kn-IN,kn;q=0.9"}).json()
    assert pub["district_name"] == "ಮಂಡ್ಯ" and "location" not in pub and "land_size_acres" not in pub
    assert set(pub) == {"user_id", "display_name", "district_code", "state_code", "crop_codes",
                        "expertise_crop_codes", "district_name"}
    client.patch("/api/v1/profiles/me", headers=h, json={"share_exact_location": True})
    assert "location" in client.get(f"/api/v1/profiles/{uid}", headers=other).json()
    assert client.get(f"/api/v1/profiles/{uuid.uuid4()}", headers=other).status_code == 404


def test_expertise_requires_expert_role_and_follows_role_changes(client, keys):
    uid = registered(client)
    h = keys.headers(uid)
    assert client.patch("/api/v1/profiles/me", headers=h, json={"expertise_crop_codes": ["tomato"]}).status_code == 403
    deliver(client, "identity.role.changed.v1", {"user_id": uid, "roles": ["expert", "farmer"], "status": "active",
                                                 "identity_version": 2, "changed_by": "admin", "reason": "verified"})
    r = client.patch("/api/v1/profiles/me", headers=h, json={"expertise_crop_codes": ["tomato", "potato"]})
    assert r.status_code == 200 and r.json()["expertise_crop_codes"] == ["potato", "tomato"]
    deliver(client, "identity.role.changed.v1", {"user_id": uid, "roles": ["farmer"], "status": "active",
                                                 "identity_version": 3, "changed_by": "admin", "reason": "revoked"})
    assert client.get("/api/v1/profiles/me", headers=h).json()["expertise_crop_codes"] == []


def test_deleted_user_profile_is_removed(client, keys):  # BR-IDN-007
    uid = registered(client)
    deliver(client, "identity.user.deleted.v1", {"user_id": uid, "identity_version": 2,
                                                 "deleted_at": "2026-12-21T00:00:00Z"})
    assert client.get(f"/api/v1/profiles/{uid}", headers=keys.headers()).status_code == 404


def test_catalogues_are_localised_and_public(client):
    crops = client.get("/api/v1/catalogue/crops", params={"lang": "hi"}).json()["items"]
    tomato = next(c for c in crops if c["code"] == "tomato")
    assert tomato["name"] == "टमाटर" and tomato["in_disease_scope"] and tomato["in_market_scope"]
    assert {c["code"] for c in crops if c["in_market_scope"]} == {"tomato", "onion", "potato", "rice", "maize", "wheat"}
    d = client.get("/api/v1/catalogue/districts", params={"state": "ka"}, headers={"Accept-Language": "kn"}).json()
    assert len(d["items"]) == 31 and any(i["name"] == "ಮೈಸೂರು" for i in d["items"])
    assert client.get("/api/v1/profiles/me").status_code == 401


async def test_grpc_get_profile_for_the_assistant(client, keys):  # FR-AST-006, AGN-DOC-06 §7 call table
    import pytest
    from agn_common.db import make_engine, make_sessionmaker
    from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
    from agn_proto.agronova.profile.v1 import profile_pb2 as pb
    from agn_proto.agronova.profile.v1 import profile_pb2_grpc as pbg
    from app.grpc_api import ProfileServicer
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    uid = registered(client)
    h = keys.headers(uid)
    assert client.patch("/api/v1/profiles/me", headers={**h, "If-Match": 'W/"1"'}, json={
        "district_code": "KA-KLR", "crop_codes": ["tomato", "ragi"]}).status_code == 200
    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("profile-service", "assistant-service", "market-data-service")}
    engine = make_engine(client.app_state.settings.database_url)

    class _App:  # servicer bound to this test loop's engine
        class state:
            profiles = client.app_state.profiles
            sessionmaker = make_sessionmaker(engine)

    server = grpc_server(ServiceIdentity("profile-service", key, pubs))
    pbg.add_ProfileServicer_to_server(ProfileServicer(_App), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        assistant = ServiceClient(ServiceIdentity("assistant-service", key, pubs), "profile-service",
                                  f"127.0.0.1:{port}", pbg.ProfileStub)
        r = await assistant.call("GetProfile", pb.GetProfileRequest(user_id=uid))
        assert (r.language, r.district_code, r.state_code, sorted(r.crops)) == ("kn", "KA-KLR", "KA", ["ragi", "tomato"])
        with pytest.raises(Exception, match="PLT_NOT_FOUND"):
            await assistant.call("GetProfile", pb.GetProfileRequest(user_id=str(uuid.uuid4())))
        with pytest.raises(RuntimeError, match="not in the call table"):  # only listed callers get a client
            ServiceClient(ServiceIdentity("market-data-service", key, pubs), "profile-service",
                          f"127.0.0.1:{port}", pbg.ProfileStub)
    finally:
        await server.stop(0)
        await engine.dispose()
