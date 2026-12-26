"""AGN-DOC-21 release tooling (tools/release.py): commit titles, version bumps, contract compatibility (§7.1) and the
migration linter (§8). The semantic-version and schema properties are TS-01 property tests (AGN-DOC-22 §14)."""
import pathlib
import sys

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import release as R  # noqa: E402

SET = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def test_commit_titles():  # AGN-DOC-21 §3
    assert R.check_commit("feat(market-data): forecast explanations") == []
    assert R.check_commit("fix(agn-common)!: strict role checks") == []
    assert R.check_commit("docs: runbooks") == []
    assert R.check_commit("Added stuff")  # not a Conventional Commit
    assert R.check_commit("feature(disease): x")  # unknown type
    assert "unknown scope" in R.check_commit("fix(payments): x")[0]


def test_bumps_follow_the_commit_types():  # AGN-DOC-21 §4
    c = lambda t, b=False: {"type": t, "breaking": b}  # noqa: E731
    assert R.bump_kind([c("docs"), c("test")]) is None
    assert R.bump_kind([c("fix"), c("perf")]) == "patch"
    assert R.bump_kind([c("fix"), c("feat")]) == "minor"
    assert R.bump_kind([c("fix", True)]) == "major"
    assert R.parse_commit("fix: a", "BREAKING CHANGE: b")["breaking"] is True
    assert R.next_version("1.3.0", "major") == "2.0.0" and R.next_version("0.4.2", "major") == "0.5.0"


ver = st.tuples(*[st.integers(0, 30)] * 3).map(lambda t: f"{t[0]}.{t[1]}.{t[2]}")


@SET
@given(ver, st.sampled_from(["major", "minor", "patch"]))
def test_version_bumps_always_increase(v, kind):  # TS-01 semantic version bumps
    n = R.next_version(v, kind)
    key = lambda s: tuple(map(int, s.split(".")))  # noqa: E731
    assert key(n) > key(v), (v, kind, n)
    if not v.startswith("0.") and kind == "major":
        assert n.endswith(".0.0")
    if kind == "patch":
        assert key(n)[:2] == key(v)[:2]


names = st.text("abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12)
schemas = st.dictionaries(names, st.sampled_from(["string", "boolean", "array", "integer"]), min_size=1,
                          max_size=8).flatmap(lambda props: st.tuples(st.just(props),
                                                                      st.lists(st.sampled_from(sorted(props)), unique=True)))


@SET
@given(schemas, st.data())
def test_schema_compatibility_rules(sc, data):  # TS-01 event schema compatibility, AGN-DOC-21 §7.1
    props, req = sc
    s = {"properties": {k: {"type": t} for k, t in props.items()}, "required": req}
    assert R.schema_changes(s, s)[0] == []  # identity is compatible
    victim = data.draw(st.sampled_from(sorted(props)))
    removed = {"properties": {k: v for k, v in s["properties"].items() if k != victim},
               "required": [r for r in req if r != victim]}
    assert R.schema_changes(s, removed)[0], "removal not flagged"
    assert R.schema_changes(removed, s)[0] == ([f"required field added: {victim}"] if victim in req else [])
    retyped = {"properties": {**s["properties"], victim: {"type": "object"}}, "required": req}
    assert R.schema_changes(s, retyped)[0]


def proto(tmp_path, name, body):
    root = tmp_path / name
    (root / "agronova/x/v1").mkdir(parents=True)
    (root / "agronova/x/v1/x.proto").write_text('syntax = "proto3";\npackage agronova.x.v1;\n' + body)
    return R.descriptors(root)["agronova/x/v1/x.proto"]


def test_proto_rules(tmp_path):  # AGN-DOC-21 §7.1 gRPC column
    old = proto(tmp_path, "a", "message M { string a = 1; int32 b = 2; }\nservice S { rpc Get(M) returns (M); }")
    same = proto(tmp_path, "b", "message M { string a = 1; int32 b = 2; string c = 3; }\n"
                                "service S { rpc Get(M) returns (M); rpc List(M) returns (stream M); }")
    assert R.proto_changes(old, same)[0] == []
    reserved = proto(tmp_path, "c", "message M { string a = 1; reserved 2; reserved \"b\"; }\n"
                                    "service S { rpc Get(M) returns (M); }")
    assert R.proto_changes(old, reserved)[0] == []
    bad = proto(tmp_path, "d", "message M { string a = 1; string b = 2; }\nservice S { rpc Get(M) returns (stream M); }")
    br = R.proto_changes(old, bad)[0]
    assert any("type changed" in b for b in br) and any("signature changed" in b for b in br)
    renamed = proto(tmp_path, "e", "message M { string a = 1; int32 bee = 2; }\nservice S { rpc Get(M) returns (M); }")
    assert R.proto_changes(old, renamed)[0] == [] and R.proto_changes(old, renamed)[2]  # review warning


def api(req_props, req_required, resp_props, params=()):
    return {"paths": {"/api/v1/x": {"post": {
        "parameters": list(params),
        "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/In"}}}},
        "responses": {"201": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Out"}}}}}}}},
        "components": {"schemas": {
            "In": {"type": "object", "properties": req_props, "required": req_required},
            "Out": {"type": "object", "properties": resp_props}}}}


def test_openapi_rules():  # AGN-DOC-21 §7.1 REST column
    s, i = {"type": "string"}, {"type": "integer"}
    old = api({"a": s}, ["a"], {"id": s, "n": i})
    assert R.openapi_changes(old, api({"a": s, "b": s}, ["a"], {"id": s, "n": i, "z": s}))[0] == []
    assert R.openapi_changes(old, api({"a": s, "b": s}, ["a", "b"], {"id": s, "n": i}))[0]  # required request field
    assert R.openapi_changes(old, api({"a": s}, ["a"], {"id": s}))[0]  # response field removed
    assert R.openapi_changes(old, api({"a": i}, ["a"], {"id": s, "n": i}))[0]  # request type changed
    q = {"in": "query", "name": "q", "required": True, "schema": s}
    assert R.openapi_changes(old, api({"a": s}, ["a"], {"id": s, "n": i}, [q]))[0]  # required parameter
    assert R.openapi_changes(old, {"paths": {}, "components": {}})[0] == ["operation removed: POST /api/v1/x"]
    optional = {"anyOf": [s, {"type": "null"}]}  # Optional[str] in FastAPI reads as the same field
    assert R.openapi_changes(api({"a": s}, ["a"], {"id": s, "n": i}),
                             api({"a": s}, ["a"], {"id": optional, "n": i}))[0] == []


def test_migration_linter_rules():  # AGN-DOC-21 §8
    clean = ('def upgrade():\n    op.execute("SET lock_timeout = \'5s\'")\n    op.add_column("t", sa.Column("c", sa.Text()))\n'
             'def downgrade():\n    op.drop_column("t", "c")\n')
    assert R.lint_migration(clean) == []
    codes = lambda src: {c for c, _ in R.lint_migration(src)}  # noqa: E731
    assert codes('def upgrade():\n    op.execute("ALTER TABLE t ADD COLUMN c text NOT NULL")\ndef downgrade():\n    pass\n') \
        == {"ML-01", "ML-04", "ML-06"}
    assert "ML-02" in codes(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))',
                                          'op.execute("CREATE INDEX ix ON t (c)")'))
    assert "ML-07" in codes(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))',
                                          'op.execute("CREATE INDEX CONCURRENTLY ix ON t (c)")'))
    assert "ML-03" in codes(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))',
                                          'op.execute("ALTER TABLE t DROP COLUMN c")'))
    assert R.lint_migration(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))',
                                          'op.execute("ALTER TABLE t DROP COLUMN c")'), ("c",)) == []
    assert "ML-05" in codes(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))', 'op.execute("DELETE FROM t")'))
    assert "ML-05" not in codes(clean.replace('op.add_column("t", sa.Column("c", sa.Text()))',
                                              'op.execute("DELETE FROM t WHERE c IS NULL")'))


def test_repository_contracts_are_compatible_with_themselves():
    assert R.compat("HEAD")[0] == []


def test_platform_manifest_records_one_combination():  # AGN-DOC-21 §10.2
    m = R.platform_manifest("2026.12.0", {"identity-service": "ghcr.io/x/identity-service@sha256:abc"})
    assert set(m["components"]) == set(R.COMPONENTS)
    assert m["components"]["identity-service"]["image"].endswith("sha256:abc")
    assert m["components"]["frontend"]["tag"].startswith("frontend/v")
    assert m["schema_heads"]["dealer-service"] and m["rest"] == "/api/v1"
    assert any(x["id"] == "leaf-classifier" for x in m["models"])
    assert R.check_manifest(m) == []


def test_platform_version_is_calendar_based():  # AGN-DOC-21 §4
    import pytest
    for bad in ("1.0.0", "2026.13.0", "26.12.0"):
        with pytest.raises(SystemExit):
            R.platform_manifest(bad)


def test_manifest_check_finds_a_consumer_left_behind():  # AGN-DOC-21 §10.2 (the identity.user.deleted case)
    m = {"events": {"identity-service": {"produces": ["identity.user.deleted.v2"], "consumes": []},
                    "profile-service": {"produces": [], "consumes": ["identity.user.deleted.v1"]}}}
    assert R.check_manifest(m) == ["profile-service consumes identity.user.deleted.v1, which no component produces"]


def test_prepare_leaves_a_prepared_release_alone(monkeypatch):  # AGN-DOC-21 §10.1: the release PR is idempotent
    monkeypatch.setattr(R, "release_plan", lambda: {c: {"current": None, "next": R.current_version(c), "bump": "initial",
                                                         "commits": []} for c in R.COMPONENTS})
    monkeypatch.setattr(R, "set_version", lambda *a: (_ for _ in ()).throw(AssertionError("must not bump")))
    assert R.prepare("2026-12-26") == []
