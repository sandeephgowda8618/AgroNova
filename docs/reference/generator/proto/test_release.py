"""Checks for AGN-DOC-21. Writes release_results.json, release_example.json and the generated workflows."""
import json, os, shutil, subprocess, sys, tempfile, textwrap
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import yaml
import release_tooling as RT
from registry import SERVICES, EVENTS
import doc06_contracts as C

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, ".."))
results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

SVC = {v[0]: k for k, v in SERVICES.items()}
NAMES = [v[0] for v in SERVICES.values()]

# ---------- 1 version bumps from Conventional Commits in a real git repository ----------
repo = tempfile.mkdtemp()
def g(*a): return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout
g("init", "-q", "-b", "main"); g("config", "user.email", "ci@agronova.local"); g("config", "user.name", "CI")
def commit(path, subject, body=""):
    p = os.path.join(repo, path); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "a").write(subject + "\n"); g("add", "-A"); g("commit", "-q", "-m", subject, *(["-m", body] if body else []))
for s in ["market-data-service", "disease-service", "messaging-service", "identity-service"]:
    commit(f"services/{s}/app.py", f"chore({s.replace('-service', '')}): initial")
    g("tag", f"{s}/v1.2.0")
commit("services/market-data-service/app.py", "feat(market-data): arrivals-weighted daily series (OQ-SQL-02)")
commit("services/market-data-service/app.py", "fix(market-data): quarantine Rs/kg prices instead of rescaling")
commit("services/disease-service/app.py", "fix(disease): blur measured on 512 px copy")
commit("services/messaging-service/app.py", "feat(messaging)!: per-producer replica versions", "BREAKING CHANGE: user_directory consumer requires identity_version")
commit("libs/resilience/breaker.py", "fix(resilience): half-open allows one trial call")
commit("docs/readme.md", "docs: update readme")
commit("services/identity-service/app.py", "update stuff")                    # not a Conventional Commit: ignored and flagged in CI
deps = {"market-data-service": [], "disease-service": ["resilience"], "messaging-service": [], "identity-service": []}
plan = RT.service_release_plan(repo, deps)
want = {"market-data-service": ("minor", "1.3.0"), "disease-service": ("patch", "1.2.1"), "messaging-service": ("major", "2.0.0"), "identity-service": (None, "1.2.0")}
got = {s: (p["bump"], p["next"]) for s, p in plan.items()}
rec("Per-service versions computed from Conventional Commits since each service's last tag", "NFR-PLT-MNT-005",
    got == want, "; ".join(f"{s.replace('-service', '')} {plan[s]['current']} → {plan[s]['next']} ({plan[s]['bump'] or 'no release'})" for s in plan))
cl = RT.changelog("messaging-service", plan["messaging-service"], "2027-01-08")
rec("Changelog generated with breaking changes first", "NFR-PLT-MNT-005", cl.splitlines()[1] == "### ⚠ Breaking changes" and "per-producer" in cl,
    " | ".join(cl.splitlines()[:3]))
rec("Shared library changes release the services that depend on them", "AGN-DOC-21 §4", plan["disease-service"]["bump"] == "patch" and len(plan["disease-service"]["commits"]) == 2,
    "libs/resilience fix included in disease-service 1.2.1 (declared dependency)")
bad = [s for s in ["update stuff", "feat(market-data): x", "Fix: thing", "feat!: drop v1"] if not RT.parse_commit(s)]
rec("Commit message check rejects non-conventional subjects", "AGN-DOC-21 §3", bad == ["update stuff", "Fix: thing"], f"rejected: {bad}")

# ---------- 2 event schema compatibility on the real AGN-DOC-06 payloads ----------
old = RT.schema_from_payload(C.PAYLOAD["identity.user.suspended.v1"])
cases = {
    "optional field added (reason_code?)": {**old, "properties": {**old["properties"], "reason_code": {"type": "string"}}},
    "required field added (actor_id)": {**old, "properties": {**old["properties"], "actor_id": {"type": "string"}}, "required": old["required"] + ["actor_id"]},
    "field removed (until)": {**old, "properties": {k: v for k, v in old["properties"].items() if k != "until"}},
    "type changed (suspended → string)": {**old, "properties": {**old["properties"], "suspended": {"type": "string"}}},
    "optional became required (until)": {**old, "required": old["required"] + ["until"]},
}
verdict = {k: ("breaking" if RT.schema_changes(old, v)[0] else "compatible") for k, v in cases.items()}
expect = {"optional field added (reason_code?)": "compatible", "required field added (actor_id)": "breaking", "field removed (until)": "breaking",
          "type changed (suspended → string)": "breaking", "optional became required (until)": "breaking"}
all_ok = all(not RT.schema_changes(RT.schema_from_payload(p), RT.schema_from_payload(p))[0] for p in C.PAYLOAD.values())
rec("Event schema check: only additive optional changes stay in .vN; others need .v(N+1)", "NFR-PLT-MNT-003; AGN-DOC-06 §2.1",
    verdict == expect and all_ok, f"{len(C.PAYLOAD)} payloads self-compatible; " + "; ".join(f"{k}: {v}" for k, v in verdict.items()))

# ---------- 3 protobuf compatibility with protoc descriptors ----------
pd = tempfile.mkdtemp()
base = '''syntax = "proto3";
package agronova.llm.v1;
service LlmInference { rpc Generate (GenerateRequest) returns (stream GenerateChunk); }
message GenerateRequest { string prompt = 1; int32 max_tokens = 2; float temperature = 3; repeated string stop = 4; }
message GenerateChunk { string text = 1; bool done = 2; string finish_reason = 3; }
'''
variants = {
    "add field and rpc": base.replace("repeated string stop = 4; }", "repeated string stop = 4; string grammar = 5; }").replace(
        "returns (stream GenerateChunk); }", "returns (stream GenerateChunk); rpc Health (GenerateRequest) returns (GenerateChunk); }"),
    "remove field, number reserved": base.replace("float temperature = 3; ", "reserved 3; reserved \"temperature\"; "),
    "remove field without reserving": base.replace("float temperature = 3; ", ""),
    "change field type": base.replace("int32 max_tokens = 2", "string max_tokens = 2"),
    "rename field": base.replace("string finish_reason = 3", "string stop_reason = 3"),
    "make stream unary": base.replace("returns (stream GenerateChunk)", "returns (GenerateChunk)"),
}
open(os.path.join(pd, "llm.proto"), "w").write(base); d0 = RT.descriptor(pd, "llm.proto")
pv = {}
for name, src in variants.items():
    vd = os.path.join(pd, name.replace(" ", "_")); os.makedirs(vd); open(os.path.join(vd, "llm.proto"), "w").write(src)
    br, ok, warn = RT.proto_changes(d0, RT.descriptor(vd, "llm.proto"))
    pv[name] = "breaking" if br else ("warning" if warn else "compatible")
expect = {"add field and rpc": "compatible", "remove field, number reserved": "compatible", "remove field without reserving": "breaking",
          "change field type": "breaking", "rename field": "warning", "make stream unary": "breaking"}
rec("Protobuf check on compiled descriptors: breaking changes need package .v2", "NFR-PLT-MNT-003; AGN-DOC-06 §2.1",
    pv == expect, "; ".join(f"{k}: {v}" for k, v in pv.items()))

# ---------- 4 migration linter ----------
GOOD = '''
def upgrade():
    op.execute("SET lock_timeout = '5s'")
    op.add_column("series", sa.Column("arrival_weighted", sa.Boolean(), nullable=True))
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY ix_series_weighted ON series (arrival_weighted)")

def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_series_weighted")
    op.drop_column("series", "arrival_weighted")
'''
FIRST_DRAFT = GOOD.replace('''    with op.get_context().autocommit_block():
        op.execute("DROP INDEX''', '''    if True:
        op.execute("DROP INDEX''')
BAD = '''
def upgrade():
    op.execute("ALTER TABLE price_observations ADD COLUMN unit varchar(10) NOT NULL")
    op.execute("CREATE INDEX ix_po_unit ON price_observations (unit)")
    op.execute("ALTER TABLE series DROP COLUMN legacy_code")

def downgrade():
    pass
'''
CONTRACT_OK = '''
def upgrade():
    op.execute("SET lock_timeout = '5s'")
    op.execute("ALTER TABLE series DROP COLUMN legacy_code")

def downgrade():
    op.execute("SET lock_timeout = '5s'")
    op.execute("ALTER TABLE series ADD COLUMN legacy_code varchar(20)")
'''
fg, fb, fc = RT.lint_migration(GOOD), RT.lint_migration(BAD), RT.lint_migration(CONTRACT_OK, previous_release_expanded=("legacy_code",))
fd = RT.lint_migration(FIRST_DRAFT)
rec("Migration linter: expand-only by default, contract steps only after an expand release", "NFR-PLT-MNT-004; AGN-DOC-09 §Migrations",
    not fg and {c for c, _ in fb} == {"ML-01", "ML-02", "ML-03", "ML-04", "ML-06"} and not fc and [c for c, _ in fd] == ["ML-07"],
    f"good: {len(fg)} findings; bad: {', '.join(sorted({c for c, _ in fb}))}; drop after the replacement shipped: {len(fc)} findings; DROP INDEX CONCURRENTLY in a transaction (caught by the round-trip run, rule added): ML-07")

# ---------- 5 Alembic upgrade → downgrade → upgrade on a copy of agn_market_data ----------
import psycopg
adm = psycopg.connect("host=/tmp port=5499 user=postgres dbname=postgres", autocommit=True)
adm.execute("DROP DATABASE IF EXISTS t_mig"); adm.execute("CREATE DATABASE t_mig TEMPLATE agn_market_data")
mig = tempfile.mkdtemp(); os.makedirs(os.path.join(mig, "versions"))
open(os.path.join(mig, "env.py"), "w").write(textwrap.dedent('''
    from alembic import context
    from sqlalchemy import create_engine
    eng = create_engine(context.config.get_main_option("sqlalchemy.url"))
    with eng.connect() as conn:
        context.configure(connection=conn, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
'''))
open(os.path.join(mig, "script.py.mako"), "w").write("")
open(os.path.join(mig, "versions", "20270105_0900_arrival_flag.py"), "w").write('revision = "20270105_0900"\ndown_revision = None\nfrom alembic import op\nimport sqlalchemy as sa\n' + GOOD)
open(os.path.join(mig, "versions", "20270106_0900_alert_note.py"), "w").write(textwrap.dedent('''
    revision = "20270106_0900"
    down_revision = "20270105_0900"
    from alembic import op
    import sqlalchemy as sa
    def upgrade():
        op.execute("SET lock_timeout = '5s'")
        op.add_column("alerts", sa.Column("note", sa.String(200), nullable=True))
    def downgrade():
        op.execute("SET lock_timeout = '5s'")
        op.drop_column("alerts", "note")
'''))
from alembic.config import Config
from alembic import command
cfg = Config(); cfg.set_main_option("script_location", mig); cfg.set_main_option("sqlalchemy.url", "postgresql+psycopg://postgres@/t_mig?host=/tmp&port=5499")
def cols():
    with psycopg.connect("host=/tmp port=5499 user=postgres dbname=t_mig") as c:
        return {r[0] for r in c.execute("SELECT table_name||'.'||column_name FROM information_schema.columns WHERE column_name IN ('arrival_weighted','note')")}
steps = []
command.upgrade(cfg, "head"); steps.append(sorted(cols()))
command.downgrade(cfg, "base"); steps.append(sorted(cols()))
command.upgrade(cfg, "head"); steps.append(sorted(cols()))
with psycopg.connect("host=/tmp port=5499 user=postgres dbname=t_mig") as c:
    head = c.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    idx = c.execute("SELECT count(*) FROM pg_indexes WHERE indexname='ix_series_weighted'").fetchone()[0]
adm.execute("DROP DATABASE IF EXISTS t_mig WITH (FORCE)")
rec("Alembic upgrade → downgrade → upgrade on a copy of a real service database", "NFR-PLT-MNT-004",
    steps[0] == steps[2] == ["alerts.note", "series.arrival_weighted"] and steps[1] == [] and head == "20270106_0900" and idx == 1,
    f"after upgrade {len(steps[0])} new columns, after downgrade {len(steps[1])}, after re-upgrade {len(steps[2])}; head {head}; concurrent index built outside the transaction")

# ---------- 6 platform release manifest ----------
manifest = {"platform": "2027.01.0", "services": {}}
for e, (prod, key, cons) in EVENTS.items():
    for p in ([SERVICES[x][0] for x in SERVICES] if prod == "all" else [SERVICES[prod][0]]):
        manifest["services"].setdefault(p, {"version": "1.0.0", "produces": [], "consumes": []})
        if prod != "all" or p == "identity-service": manifest["services"][p]["produces"].append(e)
    for cs in cons:
        manifest["services"].setdefault(SERVICES[cs][0], {"version": "1.0.0", "produces": [], "consumes": []})["consumes"].append(e)
for k, v in SERVICES.items():
    s = manifest["services"].setdefault(v[0], {"version": "1.0.0", "produces": [], "consumes": []})
    s["db"] = v[1]; s["schema_head"] = "20270105_0900" if v[1] else None
manifest["models"] = {"leaf-classifier": "1.0.0", "qwen3-1.7b-q4km": "1.0.0", "chronos-bolt-small": "1.0.0"}
p_ok = RT.check_manifest(manifest, EVENTS)
broken = json.loads(json.dumps(manifest))
broken["services"]["identity-service"]["produces"] = [e if e != "identity.user.deleted.v1" else "identity.user.deleted.v2" for e in broken["services"]["identity-service"]["produces"]]
p_bad = RT.check_manifest(broken, EVENTS)
json.dump(manifest, open(os.path.join(ROOT, "release_example.json"), "w"), indent=1)
rec("Platform release manifest: every consumed event version is still produced", "AGN-DOC-06 §2.1; AGN-DOC-21 §6",
    not p_ok and len(p_bad) == 8, f"consistent manifest: 0 problems; producer switching identity.user.deleted to .v2 without dual publishing: {len(p_bad)} consumers left without their event")

# ---------- 7 GitHub Actions workflows validated by actionlint ----------
wf = os.path.join(HERE, "workflows"); shutil.rmtree(wf, ignore_errors=True); os.makedirs(wf)
filters = "\n".join(f"{n}: ['services/{n}/**', 'libs/**', 'contracts/**']" for n in NAMES)
ci = {
 "name": "ci", "on": {"pull_request": {"branches": ["main"]}, "merge_group": {}},
 "permissions": {"contents": "read"}, "concurrency": {"group": "ci-${{ github.ref }}", "cancel-in-progress": True},
 "jobs": {
  "commits": {"runs-on": "ubuntu-24.04", "steps": [{"uses": "actions/checkout@v4", "with": {"fetch-depth": 0}},
      {"name": "Check pull request title is a Conventional Commit", "env": {"TITLE": "${{ github.event.pull_request.title }}"},
       "run": "python tools/release/check_commit.py \"$TITLE\""}]},
  "changes": {"runs-on": "ubuntu-24.04", "outputs": {"services": "${{ steps.f.outputs.changes }}"},
      "steps": [{"uses": "actions/checkout@v4"}, {"id": "f", "uses": "dorny/paths-filter@v3", "with": {"filters": filters}}]},
  "service": {"needs": "changes", "if": "${{ needs.changes.outputs.services != '[]' }}", "runs-on": "ubuntu-24.04",
      "strategy": {"fail-fast": False, "matrix": {"service": "${{ fromJSON(needs.changes.outputs.services) }}"}},
      "services": {"postgres": {"image": "postgis/postgis:16-3.4", "env": {"POSTGRES_PASSWORD": "ci"}, "ports": ["5432:5432"],
                                "options": "--health-cmd pg_isready --health-interval 5s --health-retries 10"}},
      "defaults": {"run": {"working-directory": "services/${{ matrix.service }}"}},
      "steps": [{"uses": "actions/checkout@v4"}, {"uses": "astral-sh/setup-uv@v5"},
                {"name": "Install", "run": "uv sync --frozen"},
                {"name": "Lint and format", "run": "uv run ruff check . && uv run ruff format --check ."},
                {"name": "Type check", "run": "uv run mypy --strict src"},
                {"name": "Template conformance", "run": "uv run python ../../tools/ci/check_template.py ."},
                {"name": "Unit tests with coverage", "run": "uv run pytest tests/unit --cov=src --cov-fail-under=85"},
                {"name": "Migrations up, down, up", "env": {"DATABASE_URL": "postgresql+psycopg://postgres:ci@localhost:5432/postgres"},
                 "run": "uv run python ../../tools/ci/migration_roundtrip.py"},
                {"name": "Migration lint", "run": "uv run python ../../tools/release/lint_migrations.py migrations/versions"},
                {"name": "Static security analysis", "run": "uv run bandit -q -r src"},
                {"name": "Dependency audit", "run": "uv run pip-audit --strict"}]},
  "contracts": {"runs-on": "ubuntu-24.04", "steps": [{"uses": "actions/checkout@v4", "with": {"fetch-depth": 0}},
      {"name": "Protobuf compatibility against main", "run": "python tools/release/proto_compat.py --against origin/main contracts/proto"},
      {"name": "Event schema compatibility against main", "run": "python tools/release/schema_compat.py --against origin/main contracts/events"},
      {"name": "OpenAPI compatibility against main", "run": "oasdiff breaking --fail-on ERR <(git show origin/main:contracts/openapi/agronova.yaml) contracts/openapi/agronova.yaml"},
      {"name": "Contract tests (authorization matrix, payload examples)", "run": "pytest tests/contract"}]},
  "frontend": {"runs-on": "ubuntu-24.04", "defaults": {"run": {"working-directory": "frontend"}}, "steps": [
      {"uses": "actions/checkout@v4"}, {"uses": "pnpm/action-setup@v4"}, {"uses": "actions/setup-node@v4", "with": {"node-version": "22", "cache": "pnpm", "cache-dependency-path": "frontend/pnpm-lock.yaml"}},
      {"run": "pnpm install --frozen-lockfile"}, {"run": "pnpm lint && pnpm typecheck"}, {"run": "pnpm test -- --coverage"}, {"run": "pnpm build"}]},
  "security": {"runs-on": "ubuntu-24.04", "steps": [{"uses": "actions/checkout@v4", "with": {"fetch-depth": 0}},
      {"uses": "gitleaks/gitleaks-action@v2", "env": {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}},
      {"name": "Filesystem vulnerability scan", "uses": "aquasecurity/trivy-action@0.28.0", "with": {"scan-type": "fs", "severity": "CRITICAL,HIGH", "exit-code": "1"}},
      {"name": "Licence check (dependencies and model manifest)", "run": "python tools/ci/licence_check.py"}]},
  "docs": {"runs-on": "ubuntu-24.04", "steps": [{"uses": "actions/checkout@v4"}, {"uses": "actions/setup-python@v5", "with": {"python-version": "3.12"}},
      {"run": "pip install reportlab"}, {"name": "Reference documents build and are consistent", "run": "cd docs/_generator && python build_all.py && python check_refs.py ../pdf"}]},
  "images": {"needs": ["service"], "runs-on": "ubuntu-24.04",
      "strategy": {"matrix": {"service": "${{ fromJSON(needs.changes.outputs.services) }}"}},
      "steps": [{"uses": "actions/checkout@v4"}, {"uses": "docker/setup-buildx-action@v3"},
                {"uses": "docker/build-push-action@v6", "with": {"context": "services/${{ matrix.service }}", "push": False, "load": True,
                 "tags": "agronova/${{ matrix.service }}:pr-${{ github.event.pull_request.number }}", "cache-from": "type=gha", "cache-to": "type=gha,mode=max"}},
                {"name": "Image vulnerability scan", "uses": "aquasecurity/trivy-action@0.28.0",
                 "with": {"image-ref": "agronova/${{ matrix.service }}:pr-${{ github.event.pull_request.number }}", "severity": "CRITICAL,HIGH", "exit-code": "1"}}]},
 }}
ci["jobs"]["images"]["needs"] = ["changes", "service"]
release = {
 "name": "release", "on": {"push": {"branches": ["main"]}},
 "permissions": {"contents": "write", "pull-requests": "write", "packages": "write", "id-token": "write"},
 "jobs": {
  "release-please": {"runs-on": "ubuntu-24.04", "outputs": {"releases": "${{ steps.rp.outputs.paths_released }}"},
      "steps": [{"id": "rp", "uses": "googleapis/release-please-action@v4", "with": {"config-file": "release-please-config.json", "manifest-file": ".release-please-manifest.json"}}]},
  "publish": {"needs": "release-please", "if": "${{ needs.release-please.outputs.releases != '[]' }}", "runs-on": "ubuntu-24.04",
      "strategy": {"matrix": {"path": "${{ fromJSON(needs.release-please.outputs.releases) }}"}},
      "steps": [{"uses": "actions/checkout@v4"},
                {"id": "meta", "name": "Read version", "run": "echo \"version=$(jq -r --arg p \"${{ matrix.path }}\" '.[$p]' .release-please-manifest.json)\" >> \"$GITHUB_OUTPUT\"\necho \"name=$(basename \"${{ matrix.path }}\")\" >> \"$GITHUB_OUTPUT\""},
                {"uses": "docker/setup-buildx-action@v3"},
                {"uses": "docker/login-action@v3", "with": {"registry": "ghcr.io", "username": "${{ github.actor }}", "password": "${{ secrets.GITHUB_TOKEN }}"}},
                {"id": "build", "uses": "docker/build-push-action@v6", "with": {"context": "${{ matrix.path }}", "push": True, "provenance": "mode=max", "sbom": True,
                 "tags": "ghcr.io/${{ github.repository_owner }}/${{ steps.meta.outputs.name }}:${{ steps.meta.outputs.version }}",
                 "labels": "org.opencontainers.image.version=${{ steps.meta.outputs.version }}\norg.opencontainers.image.revision=${{ github.sha }}"}},
                {"uses": "sigstore/cosign-installer@v3"},
                {"name": "Sign image (keyless)", "run": "cosign sign --yes \"ghcr.io/${{ github.repository_owner }}/${{ steps.meta.outputs.name }}@${{ steps.build.outputs.digest }}\""},
                {"uses": "anchore/sbom-action@v0", "with": {"image": "ghcr.io/${{ github.repository_owner }}/${{ steps.meta.outputs.name }}:${{ steps.meta.outputs.version }}", "format": "spdx-json"}}]},
 }}
platform = {
 "name": "platform-release", "on": {"workflow_dispatch": {"inputs": {"version": {"description": "Platform release (YYYY.MM.N)", "required": True}}}},
 "permissions": {"contents": "write"},
 "jobs": {"platform": {"runs-on": "ubuntu-24.04", "steps": [{"uses": "actions/checkout@v4", "with": {"fetch-depth": 0}},
     {"name": "Assemble manifest from latest service tags, schema heads and model registry", "env": {"VERSION": "${{ inputs.version }}"},
      "run": "python tools/release/platform_manifest.py --version \"$VERSION\" > platform-manifest.json"},
     {"name": "Compatibility check", "run": "python tools/release/check_manifest.py platform-manifest.json"},
     {"name": "Full system test on the exact images", "run": "docker compose -f infrastructure/compose.yaml --profile test up --abort-on-container-exit --exit-code-from system-tests"},
     {"name": "Tag and publish", "env": {"VERSION": "${{ inputs.version }}", "GH_TOKEN": "${{ github.token }}"},
      "run": "git tag \"platform/v$VERSION\" && git push origin \"platform/v$VERSION\"\ngh release create \"platform/v$VERSION\" platform-manifest.json --title \"AgroNova $VERSION\" --notes-file docs/release-notes/$VERSION.md"}]}}}
nightly = {
 "name": "nightly", "on": {"schedule": [{"cron": "30 20 * * *"}], "workflow_dispatch": {}},
 "permissions": {"contents": "read"},
 "jobs": {"system": {"runs-on": "ubuntu-24.04", "timeout-minutes": 90, "steps": [{"uses": "actions/checkout@v4"},
     {"name": "Integration and failure-injection tests (infra profile, real Kafka)", "run": "docker compose -f infrastructure/compose.yaml --profile infra --profile test up --abort-on-container-exit --exit-code-from system-tests"},
     {"name": "AI golden sets (assistant, disease, voice, forecasting)", "run": "python tools/eval/run_golden.py --fail-on-regression"},
     {"uses": "actions/upload-artifact@v4", "with": {"name": "nightly-reports", "path": "reports/"}}]}}}
for name, w in [("ci", ci), ("release", release), ("platform-release", platform), ("nightly", nightly)]:
    open(os.path.join(wf, f"{name}.yml"), "w").write(yaml.safe_dump(w, sort_keys=False, width=200).replace("'on':", "on:"))
r = subprocess.run(["actionlint", "-shellcheck=", "-color=false", *sorted(os.path.join(wf, f) for f in os.listdir(wf))], capture_output=True, text=True)
njobs = sum(len(w["jobs"]) for w in (ci, release, platform, nightly))
rec("GitHub Actions workflows generated and validated by actionlint", "AGN-DOC-21 §5", r.returncode == 0,
    f"4 workflows, {njobs} jobs, {len(NAMES)} service path filters; actionlint: {'no findings' if r.returncode == 0 else r.stdout[:300]}")

# release-please monorepo config
rp_cfg = {"release-type": "python", "include-component-in-tag": True, "tag-separator": "/", "separate-pull-requests": False,
          "packages": {f"services/{n}": {"component": n, "changelog-path": "CHANGELOG.md"} for n in NAMES} | {"frontend": {"component": "frontend", "release-type": "node"}}}
json.dump(rp_cfg, open(os.path.join(HERE, "release-please-config.json"), "w"), indent=1)
json.dump(results, open(os.path.join(ROOT, "release_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
