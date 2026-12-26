"""Release tooling (AGN-DOC-21), adapted from the reference prototype docs/reference/generator/proto/release_tooling.py.

  python tools/release.py check-commit "<title>"   Conventional Commit title with a known type and scope (§3)
  python tools/release.py compat --base <ref>      no breaking event, gRPC or REST change since <ref> (§7.1)
  python tools/release.py lint-migrations          ML-01 … ML-07 on every revision after the initial schema (§8)
  python tools/release.py plan                     next version of every component from its commits (§4)
  python tools/release.py prepare                  apply the plan: set versions, prepend each CHANGELOG.md (§4, §10.1)
  python tools/release.py manifest --platform YYYY.MM.N [--images images.json] [--out FILE]
                                                   platform manifest (§10.2): versions, images, schema heads, contracts
  python tools/release.py check-manifest FILE      every consumed event version is still produced (§10.2)
  python tools/release.py untagged                 JSON list of components whose version has no tag yet (§10.1)
  python tools/release.py notes <component>        the latest CHANGELOG.md entry of a component (release notes)

Exit status 1 on any finding, so each subcommand can be a CI gate.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- §3 commits, §4 versions
TYPES = {"feat": "Features", "fix": "Bug fixes", "perf": "Performance", "revert": "Reverts", "refactor": None,
         "docs": None, "test": None, "build": None, "ci": None, "chore": None}
CC = re.compile(r"^(?P<type>[a-z]+)(\((?P<scope>[a-z0-9-]+)\))?(?P<bang>!)?: (?P<desc>\S.*)$")
SERVICES = sorted(p.name for p in (ROOT / "services").glob("*-service"))
LIBS = sorted(p.name for p in (ROOT / "libs").iterdir() if p.is_dir() and not p.name.startswith("."))
# Scope: a service short name (market-data, disease …) or a library (§3); the other top-level areas of the §3
# layout are accepted for changes that belong to no single service.
SCOPES = ({s.removesuffix("-service") for s in SERVICES} | {lib.replace("_", "-") for lib in LIBS}
          | {"frontend", "contracts", "ml", "infrastructure", "tools", "docs", "deps", "release", "ci"})
COMPONENTS = {**{s: [f"services/{s}/", "libs/"] for s in SERVICES}, "frontend": ["frontend/"]}


def parse_commit(subject: str, body: str = "") -> dict[str, Any] | None:
    m = CC.match(subject.strip())
    if not m or m["type"] not in TYPES:
        return None
    return {"type": m["type"], "scope": m["scope"], "desc": m["desc"],
            "breaking": bool(m["bang"]) or "BREAKING CHANGE:" in body}


def check_commit(title: str) -> list[str]:
    c = parse_commit(title)
    if c is None:
        return [f"not a Conventional Commit 'type(scope): description' with type in {', '.join(TYPES)}"]
    if c["scope"] and c["scope"] not in SCOPES:
        return [f"unknown scope '{c['scope']}': use a service short name, a library or one of "
                "frontend, contracts, ml, infrastructure, tools, docs, deps"]
    return []


def bump_kind(commits: list[dict[str, Any]]) -> str | None:
    if any(c["breaking"] for c in commits):
        return "major"
    if any(c["type"] == "feat" for c in commits):
        return "minor"
    if any(c["type"] in ("fix", "perf", "revert") for c in commits):
        return "patch"
    return None


def next_version(version: str, kind: str | None) -> str:
    major, minor, patch = map(int, version.split("."))
    if kind is None:
        return version
    if major == 0 and kind == "major":  # before 1.0.0 a breaking change bumps the minor version (§4)
        return f"0.{minor + 1}.0"
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}[kind]


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def release_plan(first_release: str = "1.0.0") -> dict[str, dict[str, Any]]:
    """Commits touching each component (or a shared library) since its last tag <component>/vX.Y.Z. A component
    without a tag gets its first release, which AGN-DOC-21 starts at 1.0.0 for the baseline."""
    plan = {}
    for comp, paths in COMPONENTS.items():
        tags = git("tag", "--list", f"{comp}/v*", "--sort=-v:refname").split()
        rng = [f"{tags[0]}..HEAD"] if tags else []
        raw = git("log", *rng, "--format=%h%x1f%s%x1f%b%x1e", "--", *paths)
        commits = []
        for rec in filter(None, raw.split("\x1e")):
            sha, subject, body = (rec.strip("\n").split("\x1f") + ["", ""])[:3]
            if c := parse_commit(subject, body):
                commits.append({**c, "sha": sha.strip()})
        if tags:
            current = tags[0].split("/v")[1]
            kind = bump_kind(commits)
            plan[comp] = {"current": current, "next": next_version(current, kind), "bump": kind, "commits": commits}
        else:
            plan[comp] = {"current": None, "next": first_release, "bump": "initial", "commits": commits}
    return plan


def changelog(component: str, entry: dict[str, Any], date: str) -> str:
    out = [f"## {component} {entry['next']} ({date})"]
    breaking = [c for c in entry["commits"] if c["breaking"]]
    if breaking:
        out += ["", "### ⚠ Breaking changes", ""] + [f"- {c['desc']} ({c['sha']})" for c in breaking]
    for kind, title in TYPES.items():
        items = [c for c in entry["commits"] if c["type"] == kind and title]
        if items:
            out += ["", f"### {title}", ""] + [f"- {c['desc']} ({c['sha']})" for c in items]
    return "\n".join(out)


# ---------------------------------------------------------------- §7.1 event schemas (JSON Schema)
def schema_changes(old: dict[str, Any], new: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(breaking, compatible) changes to an event's data schema within one version (.vN)."""
    breaking, ok = [], []
    op, np_ = old.get("properties", {}), new.get("properties", {})
    oreq, nreq = set(old.get("required", [])), set(new.get("required", []))
    for f in op:
        if f not in np_:
            breaking.append(f"field removed: {f}")
        elif op[f].get("type") != np_[f].get("type"):
            breaking.append(f"type changed: {f} {op[f].get('type')} → {np_[f].get('type')}")
        else:
            oe, ne = set(op[f].get("enum", [])), set(np_[f].get("enum", []))
            if oe - ne:
                breaking.append(f"enum value removed: {f} {sorted(oe - ne)}")
            if ne - oe:
                ok.append(f"enum value added: {f} {sorted(ne - oe)} (tolerant readers map unknown values)")
    for f in np_:
        if f not in op:
            (breaking if f in nreq else ok).append(f"{'required' if f in nreq else 'optional'} field added: {f}")
    for f in (nreq - oreq) & set(op):
        breaking.append(f"field became required: {f}")
    return breaking, ok


# ---------------------------------------------------------------- §7.1 gRPC (descriptor comparison)
def descriptors(proto_root: pathlib.Path) -> dict[str, Any]:
    from google.protobuf import descriptor_pb2
    from grpc_tools import protoc
    files = sorted(str(p.relative_to(proto_root)) for p in proto_root.rglob("*.proto"))
    if not files:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "set.pb"
        if protoc.main(["protoc", f"-I{proto_root}", f"--descriptor_set_out={out}", *files]) != 0:
            raise RuntimeError(f"protoc failed on {proto_root}")
        fds = descriptor_pb2.FileDescriptorSet.FromString(out.read_bytes())
    return {f.name: f for f in fds.file}


def proto_changes(old: Any, new: Any) -> tuple[list[str], list[str], list[str]]:
    """(breaking, compatible, warnings) between two versions of one .proto file."""
    breaking, ok, warn = [], [], []
    om, nm = {m.name: m for m in old.message_type}, {m.name: m for m in new.message_type}
    for name, m in om.items():
        if name not in nm:
            breaking.append(f"message removed: {name}")
            continue
        n = nm[name]
        of, nf = {f.number: f for f in m.field}, {f.number: f for f in n.field}
        reserved = {r for rr in n.reserved_range for r in range(rr.start, rr.end)}
        for num, f in of.items():
            if num not in nf:
                (ok if num in reserved else breaking).append(
                    f"{name}.{f.name} (#{num}) removed" + (" and reserved" if num in reserved else
                                                          " without reserving its number"))
                continue
            g = nf[num]
            if (g.type, g.type_name) != (f.type, f.type_name):
                breaking.append(f"{name}.{f.name} (#{num}) type changed")
            if g.label != f.label:
                breaking.append(f"{name}.{f.name} (#{num}) cardinality changed")
            if g.name != f.name:
                warn.append(f"{name}.{f.name} (#{num}) renamed to {g.name}: wire-compatible, breaks JSON mapping")
        for num, g in nf.items():
            if num not in of:
                (breaking if num in reserved else ok).append(
                    f"{name}.{g.name} (#{num}) added" + (" reusing a reserved number" if num in reserved else ""))
    ok += [f"message added: {name}" for name in nm if name not in om]
    os_ = {s.name: {m.name: m for m in s.method} for s in old.service}
    ns = {s.name: {m.name: m for m in s.method} for s in new.service}
    for svc, methods in os_.items():
        for mname, m in methods.items():
            n = ns.get(svc, {}).get(mname)
            if n is None:
                breaking.append(f"rpc removed: {svc}.{mname}")
            elif (n.input_type, n.output_type, n.client_streaming, n.server_streaming) != (
                    m.input_type, m.output_type, m.client_streaming, m.server_streaming):
                breaking.append(f"rpc signature changed: {svc}.{mname}")
        ok += [f"rpc added: {svc}.{mname}" for mname in ns.get(svc, {}) if mname not in methods]
    if old.package != new.package:
        breaking.append(f"package changed {old.package} → {new.package}")
    return breaking, ok, warn


# ---------------------------------------------------------------- §7.1 REST (OpenAPI)
def flatten(schema: dict[str, Any], doc: dict[str, Any], prefix: str = "", required: bool = True,
            seen: frozenset[str] = frozenset()) -> dict[str, tuple[str, frozenset, bool]]:
    """Every field of a request or response schema as path → (type, enum values, required)."""
    ref = schema.get("$ref")
    if ref:
        if ref in seen:  # recursive schema: stop at the second visit
            return {}
        seen = seen | {ref}
        schema = doc["components"]["schemas"][ref.rsplit("/", 1)[1]]
    variants = [s for s in schema.get("anyOf", schema.get("oneOf", [])) if s.get("type") != "null"]
    if len(variants) == 1:
        return flatten(variants[0], doc, prefix, required, seen)
    kind = schema.get("type", "object" if "properties" in schema else "any" if not variants else "union")
    out = {prefix: (kind, frozenset(map(str, schema.get("enum", []))), required)} if prefix else {}
    if kind == "array" and "items" in schema:
        out.update(flatten(schema["items"], doc, f"{prefix}[]", True, seen))
    req = set(schema.get("required", []))
    for name, sub in schema.get("properties", {}).items():
        out.update(flatten(sub, doc, f"{prefix}.{name}" if prefix else name, name in req, seen))
    return out


def _body(op: dict[str, Any]) -> dict[str, Any] | None:
    content = (op.get("requestBody") or {}).get("content", {})
    media = content.get("application/json") or next(iter(content.values()), None)
    return media.get("schema") if media else None


def openapi_changes(old: dict[str, Any], new: dict[str, Any]) -> tuple[list[str], list[str]]:
    breaking, ok = [], []
    methods = ("get", "put", "post", "patch", "delete")
    for path, ops in old.get("paths", {}).items():
        for method in methods:
            if method not in ops:
                continue
            where = f"{method.upper()} {path}"
            nop = new.get("paths", {}).get(path, {}).get(method)
            if nop is None:
                breaking.append(f"operation removed: {where}")
                continue
            oop = ops[method]
            oparams = {(p["in"], p["name"]): p for p in oop.get("parameters", [])}
            for p in nop.get("parameters", []):
                if p.get("required") and (p["in"], p["name"]) not in oparams:
                    breaking.append(f"{where}: required {p['in']} parameter added: {p['name']}")
            # requests: new required fields, type changes and removed enum values break callers
            ob, nb = _body(oop), _body(nop)
            if ob is not None or nb is not None:
                of = flatten(ob, old) if ob else {}
                nf = flatten(nb, new) if nb else {}
                for f, (kind, enum, req) in nf.items():
                    parent = f.rsplit(".", 1)[0] if "." in f else ""
                    if f not in of and req and (not parent or parent in of):
                        breaking.append(f"{where}: required request field added: {f}")
                    elif f in of and of[f][0] != kind:
                        breaking.append(f"{where}: request field type changed: {f} {of[f][0]} → {kind}")
                    elif f in of and of[f][1] - enum:
                        breaking.append(f"{where}: request enum value removed: {f} {sorted(of[f][1] - enum)}")
                    elif f in of and req and not of[f][2]:
                        breaking.append(f"{where}: request field became required: {f}")
            # responses: removed fields, type changes and removed success codes break readers
            for code, resp in oop.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                nresp = nop.get("responses", {}).get(code)
                if nresp is None:
                    breaking.append(f"{where}: response {code} removed")
                    continue
                os_ = (resp.get("content", {}).get("application/json") or {}).get("schema")
                ns_ = (nresp.get("content", {}).get("application/json") or {}).get("schema")
                if not os_:
                    continue
                of, nf = flatten(os_, old), flatten(ns_ or {}, new)
                for f, (kind, _enum, _req) in of.items():
                    if f not in nf:
                        breaking.append(f"{where}: response field removed: {f}")
                    elif nf[f][0] != kind and "any" not in (kind, nf[f][0]):
                        breaking.append(f"{where}: response field type changed: {f} {kind} → {nf[f][0]}")
                ok += [f"{where}: response field added: {f}" for f in nf if f not in of]
    for path, ops in new.get("paths", {}).items():
        ok += [f"operation added: {m.upper()} {path}" for m in methods
               if m in ops and m not in old.get("paths", {}).get(path, {})]
    return breaking, ok


# ---------------------------------------------------------------- compatibility against a git ref
def tree_at(ref: str, subdir: str, dest: pathlib.Path) -> pathlib.Path:
    """Extract <subdir> of the tree at <ref> into dest; an empty directory if it did not exist then."""
    proc = subprocess.run(["git", "-C", str(ROOT), "archive", ref, subdir], capture_output=True)
    if proc.returncode == 0:
        with tarfile.open(fileobj=BytesIO(proc.stdout)) as tar:
            tar.extractall(dest, filter="data")
    (dest / subdir).mkdir(parents=True, exist_ok=True)
    return dest / subdir


def compat(base: str) -> tuple[list[str], list[str], list[str]]:
    breaking, ok, warn = [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        old_root = tree_at(base, "contracts", pathlib.Path(tmp))
        new_root = ROOT / "contracts"
        for kind in ("events", "openapi"):
            for old in sorted((old_root / kind).glob("*.json")):
                new = new_root / kind / old.name
                label = f"{kind}/{old.name}"
                if not new.exists():
                    breaking.append(f"{label}: removed (retire a version only through AGN-DOC-21 §7.2)")
                    continue
                fn = schema_changes if kind == "events" else openapi_changes
                b, o = fn(json.loads(old.read_text()), json.loads(new.read_text()))
                breaking += [f"{label}: {x}" for x in b]
                ok += [f"{label}: {x}" for x in o]
        old_d, new_d = descriptors(old_root / "proto"), descriptors(new_root / "proto")
        for name, od in old_d.items():
            if name not in new_d:
                breaking.append(f"proto/{name}: removed")
                continue
            b, o, w = proto_changes(od, new_d[name])
            breaking += [f"proto/{name}: {x}" for x in b]
            ok += [f"proto/{name}: {x}" for x in o]
            warn += [f"proto/{name}: {x}" for x in w]
    return breaking, ok, warn


# ---------------------------------------------------------------- §8 migration linter
LINT = [
    ("ML-01", r"(?is)add\s+column\s+\w+\s+[\w()]+(?:\s+\w+)*?\s+not\s+null(?!.*default)",
     "NOT NULL column added without a default"),
    ("ML-02", r"(?i)create\s+(unique\s+)?index\s+(?!concurrently)", "Index created without CONCURRENTLY"),
    ("ML-03", r"(?i)alter\s+table\s+\w+\s+(drop\s+column|rename\s+column|alter\s+column\s+\w+\s+type)",
     "Contract step (drop, rename or type change): must follow an expand release"),
    ("ML-05", r"(?i)\btruncate\b|\bdelete\s+from\b(?![^;]*\bwhere\b)", "Unbounded data deletion"),
]


def lint_migration(src: str, previous_release_expanded: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    findings = []
    up = re.search(r"def upgrade\(\).*?(?=def downgrade|\Z)", src, re.S)
    body = up.group(0) if up else src
    if "lock_timeout" not in body:
        findings.append(("ML-04", "lock_timeout not set in upgrade()"))
    for code, rx, msg in LINT:
        for m in re.finditer(rx, body):
            if code == "ML-03":
                col = re.search(r"(?i)(?:drop|rename|alter)\s+column\s+(\w+)", body[m.start():m.end() + 80])
                if col and col.group(1) in previous_release_expanded:
                    continue  # contract of a column an earlier release already replaced
            findings.append((code, msg))
    lines = src.splitlines()
    for i, line in enumerate(lines):  # ML-07: CONCURRENTLY needs an autocommit block
        if re.search(r"(?i)concurrently", line):
            indent, inside = len(line) - len(line.lstrip()), False
            for prev in reversed(lines[:i]):
                if prev.strip().startswith("def "):
                    break
                if "autocommit_block" in prev and len(prev) - len(prev.lstrip()) < indent:
                    inside = True
                    break
            if not inside:
                findings.append(("ML-07", f"CONCURRENTLY outside an autocommit block (line {i + 1})"))
    down = re.search(r"def downgrade\(\)[^:]*:\s*(.+?)(?=\ndef |\Z)", src, re.S)
    if not down or re.fullmatch(r'\s*(?:"""[^"]*"""\s*)?(pass|\.\.\.)\s*', down.group(1)):
        findings.append(("ML-06", "downgrade() missing or empty"))
    return findings


def lint_all() -> list[str]:
    """Every revision after a service's initial schema. The initial revision creates the AGN-DOC-09 schema on an
    empty database, where locks, CONCURRENTLY and expand/contract do not apply."""
    out = []
    for path in sorted(ROOT.glob("services/*/migrations/versions/*.py")):
        src = path.read_text()
        if re.search(r"^down_revision\s*=\s*None", src, re.M):
            continue
        out += [f"{path.relative_to(ROOT)}: {code} {msg}" for code, msg in lint_migration(src)]
    return out


def component_dir(comp: str) -> pathlib.Path:
    return ROOT / ("frontend" if comp == "frontend" else f"services/{comp}")


def set_version(comp: str, version: str) -> None:
    """Write the version where the component's own tooling reads it (pyproject.toml or package.json + lock)."""
    d = component_dir(comp)
    if comp == "frontend":
        for name in ("package.json", "package-lock.json"):
            f = d / name
            data = json.loads(f.read_text())
            data["version"] = version
            if name == "package-lock.json" and "" in data.get("packages", {}):
                data["packages"][""]["version"] = version
            f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        return
    f = d / "pyproject.toml"
    f.write_text(re.sub(r'(?m)^version = "[^"]*"', f'version = "{version}"', f.read_text(), count=1))


def prepare(date: str) -> list[str]:
    """Apply the release plan: bump each releasable component and prepend its changelog entry. Tags and GitHub
    Releases are made by the release workflow once this lands on main (§10.1)."""
    done = []
    for comp, entry in release_plan().items():
        if entry["next"] in (entry["current"], current_version(comp)):
            continue  # nothing to release, or prepared already and waiting for its tag
        set_version(comp, entry["next"])
        log = component_dir(comp) / "CHANGELOG.md"
        old = log.read_text().split("\n", 2)[2] if log.exists() else ""
        log.write_text(f"# Changelog\n\n{changelog(comp, entry, date)}\n\n{old}".rstrip() + "\n")
        done.append(f"{comp} {entry['current'] or '-'} → {entry['next']}")
    return done


def schema_heads() -> dict[str, str]:
    """Alembic head per service: the revision no other revision names as its parent (§8)."""
    heads = {}
    for svc in SERVICES:
        revs, parents = set(), set()
        for f in (ROOT / "services" / svc / "migrations" / "versions").glob("*.py"):
            src = f.read_text()
            if m := re.search(r'(?m)^revision(?:: str)? = ["\']([^"\']+)', src):
                revs.add(m[1])
            if m := re.search(r"(?m)^down_revision.*$", src):
                parents |= set(re.findall(r'["\']([^"\']+)["\']', m[0]))
        if head := sorted(revs - parents):
            heads[svc] = head[-1]
    return heads


def platform_manifest(version: str, images: dict[str, str] | None = None) -> dict[str, Any]:
    """§10.2: one tested combination of component versions, image digests, schema heads, contracts and models."""
    import yaml  # a dev dependency; the other subcommands need only the standard library

    if not re.fullmatch(r"20\d\d\.(0[1-9]|1[0-2])\.\d+", version):
        raise SystemExit(f"platform version must be YYYY.MM.N, got {version}")
    reg = json.loads((ROOT / "contracts/services.json").read_text())
    svc_id = {v["name"]: k for k, v in reg.items()}
    topics = json.loads((ROOT / "infrastructure/kafka/topics.json").read_text())
    components = {}
    for comp in COMPONENTS:
        ver = current_version(comp)
        components[comp] = {"version": ver, "tag": f"{comp}/v{ver}", "image": (images or {}).get(comp)}
    events = {comp: {"produces": sorted(t["name"] for t in topics if t["producer"] in (svc_id.get(comp), "all")),
                     "consumes": sorted(t["name"] for t in topics
                                        if any(g.split(".")[0] == comp for g in t["consumer_groups"]))}
              for comp in SERVICES}
    models = [{"id": m["id"], "version": m["version"], "repo": m["repo"], "revision": m["revision"],
               "licence": m["licence"], "service": m["service"]}
              for m in yaml.safe_load((ROOT / "ml/models.yaml").read_text())["models"]]
    models.append({"id": "leaf-classifier", "version": "1.0.0", "repo": "trained in this repository (ml/disease)",
                   "revision": "ml/disease/train.py", "licence": "Apache-2.0 base; PlantVillage CC-BY-SA-3.0 data",
                   "service": "disease-service"})
    grpc = sorted({p for f in (ROOT / "contracts/proto").rglob("*.proto")
                   for p in re.findall(r"(?m)^package ([\w.]+);", f.read_text())})
    return {"platform": version, "commit": git("rev-parse", "HEAD").strip(), "components": components,
            "schema_heads": schema_heads(), "rest": "/api/v1", "grpc": grpc, "events": events, "models": models}


def current_version(comp: str) -> str:
    d = component_dir(comp)
    if comp == "frontend":
        return json.loads((d / "package.json").read_text())["version"]
    return re.search(r'(?m)^version = "([^"]+)"', (d / "pyproject.toml").read_text())[1]


def untagged() -> list[dict[str, str]]:
    tags = set(git("tag", "--list").split())
    return [{"component": c, "version": v, "tag": f"{c}/v{v}"} for c in COMPONENTS
            if f"{c}/v{(v := current_version(c))}" not in tags]


def notes(comp: str) -> str:
    text = (component_dir(comp) / "CHANGELOG.md").read_text()
    return text.split("\n## ")[1].split("\n", 1)[1].strip() if "\n## " in text else ""


def check_manifest(manifest: dict[str, Any]) -> list[str]:
    produced = {e for c in manifest["events"].values() for e in c["produces"]}
    return [f"{comp} consumes {e}, which no component produces" for comp, c in manifest["events"].items()
            for e in c["consumes"] if e not in produced]


# ---------------------------------------------------------------- command line
def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "check-commit" and len(argv) == 2:
        problems = check_commit(argv[1])
        print("\n".join(problems) or "ok")
        return 1 if problems else 0
    if cmd == "compat":
        base = argv[argv.index("--base") + 1] if "--base" in argv else "HEAD"
        breaking, ok, warn = compat(base)
        for line in ok:
            print(f"  compatible  {line}")
        for line in warn:
            print(f"  REVIEW      {line}")
        for line in breaking:
            print(f"  BREAKING    {line}")
        print(f"contracts since {base}: {len(breaking)} breaking, {len(warn)} to review, {len(ok)} compatible")
        return 1 if breaking else 0
    if cmd == "lint-migrations":
        findings = lint_all()
        print("\n".join(findings) or "migrations: no findings")
        return 1 if findings else 0
    if cmd == "plan":
        plan = release_plan()
        for comp, e in plan.items():
            print(f"{comp:28} {e['current'] or '-':>8} → {e['next']:8} ({e['bump'] or 'no release'}, "
                  f"{len(e['commits'])} conventional commits)")
        return 0
    if cmd == "prepare":
        import datetime
        print("\n".join(prepare(datetime.date.today().isoformat())) or "nothing to release")
        return 0
    if cmd == "manifest" and "--platform" in argv:
        images = json.loads(pathlib.Path(argv[argv.index("--images") + 1]).read_text()) if "--images" in argv else None
        text = json.dumps(platform_manifest(argv[argv.index("--platform") + 1], images), indent=2) + "\n"
        if "--out" in argv:
            pathlib.Path(argv[argv.index("--out") + 1]).write_text(text)
        else:
            print(text, end="")
        return 0
    if cmd == "untagged":
        print(json.dumps(untagged()))
        return 0
    if cmd == "notes" and len(argv) == 2:
        print(notes(argv[1]))
        return 0
    if cmd == "check-manifest" and len(argv) == 2:
        problems = check_manifest(json.loads(pathlib.Path(argv[1]).read_text()))
        print("\n".join(problems) or "manifest: every consumed event version is produced")
        return 1 if problems else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
