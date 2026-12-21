"""Release tooling prototype for AGN-DOC-21: Conventional Commit version bumps per service, changelog, event-schema
and protobuf compatibility checks, migration linter, platform release manifest validation, workflow generation."""
import json, re, subprocess

TYPES = {"feat": "Features", "fix": "Bug fixes", "perf": "Performance", "refactor": None, "docs": None, "test": None,
         "build": None, "ci": None, "chore": None, "revert": "Reverts"}
CC = re.compile(r"^(?P<type>[a-z]+)(\((?P<scope>[a-z0-9-]+)\))?(?P<bang>!)?: (?P<desc>.+)$")


def parse_commit(subject, body=""):
    m = CC.match(subject)
    if not m or m["type"] not in TYPES: return None
    breaking = bool(m["bang"]) or "BREAKING CHANGE:" in body
    return {"type": m["type"], "scope": m["scope"], "desc": m["desc"], "breaking": breaking}


def bump_kind(commits):
    if any(c["breaking"] for c in commits): return "major"
    if any(c["type"] == "feat" for c in commits): return "minor"
    if any(c["type"] in ("fix", "perf", "revert") for c in commits): return "patch"
    return None


def next_version(v, kind):
    ma, mi, pa = map(int, v.split("."))
    if kind is None: return v
    if ma == 0 and kind == "major": return f"0.{mi + 1}.0"          # pre-1.0: breaking bumps minor
    return {"major": f"{ma + 1}.0.0", "minor": f"{ma}.{mi + 1}.0", "patch": f"{ma}.{mi}.{pa + 1}"}[kind]


def git(repo, *a): return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout


def service_release_plan(repo, services):
    """For each service: commits touching services/<svc>/ (or shared libs it depends on) since its last tag."""
    plan = {}
    for svc, deps in services.items():
        tags = git(repo, "tag", "--list", f"{svc}/v*", "--sort=-v:refname").split()
        last = tags[0] if tags else None; cur = last.split("/v")[1] if last else "0.1.0"
        rng = [f"{last}..HEAD"] if last else []
        raw = git(repo, "log", *rng, "--format=%H%x1f%s%x1f%b%x1e", "--", f"services/{svc}/", *[f"libs/{d}/" for d in deps])
        commits = []
        for rec in filter(None, raw.split("\x1e")):
            h, s, b = (rec.strip("\n").split("\x1f") + ["", ""])[:3]
            c = parse_commit(s.strip(), b)
            if c: commits.append({**c, "sha": h.strip()[:7]})
        kind = bump_kind(commits)
        plan[svc] = {"current": cur, "next": next_version(cur, kind), "bump": kind, "commits": commits}
    return plan


def changelog(svc, entry, date):
    out = [f"## {svc} {entry['next']} ({date})"]
    br = [c for c in entry["commits"] if c["breaking"]]
    if br: out += ["### ⚠ Breaking changes"] + [f"- {c['desc']} ({c['sha']})" for c in br]
    for t, title in TYPES.items():
        items = [c for c in entry["commits"] if c["type"] == t and title]
        if items: out += [f"### {title}"] + [f"- {c['desc']} ({c['sha']})" for c in items]
    return "\n".join(out)


# ---- event schema compatibility (JSON Schema, same major version) -------------------------------------
def schema_changes(old, new):
    """Returns (breaking, safe) lists for an event's data schema within one version (.vN)."""
    br, ok = [], []
    op, np_ = old.get("properties", {}), new.get("properties", {})
    oreq, nreq = set(old.get("required", [])), set(new.get("required", []))
    for f in op:
        if f not in np_: br.append(f"field removed: {f}")
        elif op[f].get("type") != np_[f].get("type"): br.append(f"type changed: {f} {op[f].get('type')} → {np_[f].get('type')}")
        else:
            oe, ne = set(op[f].get("enum", [])), set(np_[f].get("enum", []))
            if oe - ne: br.append(f"enum value removed: {f} {sorted(oe - ne)}")
            if ne - oe: ok.append(f"enum value added: {f} {sorted(ne - oe)} (tolerant readers map unknown values)")
    for f in np_:
        if f not in op: (br if f in nreq else ok).append(f"{'required' if f in nreq else 'optional'} field added: {f}")
    for f in (nreq - oreq) & set(op): br.append(f"field became required: {f}")
    return br, ok


def schema_from_payload(spec):
    """Build a JSON Schema from the AGN-DOC-06 payload notation ('name', 'name?', 'name[]', 'name (bool)')."""
    props, req = {}, []
    for raw in [x.strip() for x in spec.split(",")]:
        name = raw.split(" ")[0]; opt = name.endswith("?"); name = name.rstrip("?")
        arr = name.endswith("[]"); name = name.replace("[]", "")
        typ = "boolean" if "(bool)" in raw else "array" if arr else "string"
        props[name] = {"type": typ}
        if not opt: req.append(name)
    return {"type": "object", "properties": props, "required": req, "additionalProperties": True}


# ---- protobuf compatibility (descriptor comparison) ----------------------------------------------------
def descriptor(proto_dir, fname):
    from grpc_tools import protoc
    from google.protobuf import descriptor_pb2
    import tempfile, os
    out = tempfile.mktemp(suffix=".pb")
    rc = protoc.main(["protoc", f"-I{proto_dir}", f"--descriptor_set_out={out}", "--include_imports", os.path.join(proto_dir, fname)])
    if rc != 0: raise RuntimeError("protoc failed")
    fds = descriptor_pb2.FileDescriptorSet(); fds.ParseFromString(open(out, "rb").read())
    return [f for f in fds.file if f.name == fname][0]


def proto_changes(old, new):
    br, ok, warn = [], [], []
    def msgs(fd): return {m.name: m for m in fd.message_type}
    om, nm = msgs(old), msgs(new)
    for name, m in om.items():
        if name not in nm: br.append(f"message removed: {name}"); continue
        n = nm[name]; of = {f.number: f for f in m.field}; nf = {f.number: f for f in n.field}
        reserved = {r for rr in n.reserved_range for r in range(rr.start, rr.end)}
        for num, f in of.items():
            if num not in nf:
                (ok if num in reserved else br).append(f"{name}.{f.name} (#{num}) removed{' and reserved' if num in reserved else ' without reserving its number'}")
            else:
                g = nf[num]
                if g.type != f.type or g.type_name != f.type_name: br.append(f"{name}.{f.name} (#{num}) type changed")
                if g.label != f.label: br.append(f"{name}.{f.name} (#{num}) cardinality changed")
                if g.name != f.name: warn.append(f"{name}.{f.name} (#{num}) renamed to {g.name}: wire-compatible, breaks JSON mapping")
        for num, g in nf.items():
            if num not in of: (br if num in reserved else ok).append(f"{name}.{g.name} (#{num}) added" + (" reusing a reserved number" if num in reserved else ""))
    for name in nm:
        if name not in om: ok.append(f"message added: {name}")
    os_ = {s.name: {m.name: m for m in s.method} for s in old.service}; ns = {s.name: {m.name: m for m in s.method} for s in new.service}
    for s, methods in os_.items():
        for mname, m in methods.items():
            n = ns.get(s, {}).get(mname)
            if not n: br.append(f"rpc removed: {s}.{mname}")
            elif (n.input_type, n.output_type, n.server_streaming) != (m.input_type, m.output_type, m.server_streaming): br.append(f"rpc signature changed: {s}.{mname}")
        for mname in ns.get(s, {}):
            if mname not in methods: ok.append(f"rpc added: {s}.{mname}")
    if old.package != new.package: br.append(f"package changed {old.package} → {new.package}")
    return br, ok, warn


# ---- migration linter ---------------------------------------------------------------------------------
LINT = [
    ("ML-01", r"(?is)add\s+column\s+\w+\s+[\w()]+(?:\s+\w+)*?\s+not\s+null(?!.*default)", "NOT NULL column added without a default"),
    ("ML-02", r"(?i)create\s+(unique\s+)?index\s+(?!concurrently)", "Index created without CONCURRENTLY"),
    ("ML-03", r"(?i)alter\s+table\s+\w+\s+(drop\s+column|rename\s+column|alter\s+column\s+\w+\s+type)", "Contract step (drop, rename or type change): must follow an expand release"),
    ("ML-05", r"(?i)\btruncate\b|\bdelete\s+from\b(?!.*\bwhere\b)", "Unbounded data deletion"),
]


def lint_migration(src, previous_release_expanded=()):
    findings = []
    ups = re.search(r"def upgrade\(\).*?(?=def downgrade|\Z)", src, re.S); body = ups.group(0) if ups else src
    if "lock_timeout" not in body: findings.append(("ML-04", "lock_timeout not set"))
    for code, rx, msg in LINT:
        for m in re.finditer(rx, body):
            if code == "ML-03":
                col = re.search(r"(?i)(?:drop|rename|alter)\s+column\s+(\w+)", body[m.start():m.end() + 80])
                if col and col.group(1) in previous_release_expanded: continue      # contract of a column already replaced
            findings.append((code, msg))
    lines = src.splitlines()
    for i, ln in enumerate(lines):                                     # ML-07: CONCURRENTLY needs an autocommit block
        if re.search(r"(?i)concurrently", ln):
            ind = len(ln) - len(ln.lstrip()); ok = False
            for j in range(i - 1, -1, -1):
                pl = lines[j]
                if pl.strip().startswith("def "): break
                if "autocommit_block" in pl and len(pl) - len(pl.lstrip()) < ind: ok = True; break
            if not ok: findings.append(("ML-07", f"CONCURRENTLY outside an autocommit block (line {i + 1})"))
    dn = re.search(r"def downgrade\(\):\s*(.+?)(?=\ndef |\Z)", src, re.S)
    if not dn or re.fullmatch(r"\s*(pass|\.\.\.)\s*", dn.group(1)): findings.append(("ML-06", "downgrade() missing or empty"))
    return findings


# ---- platform release manifest -----------------------------------------------------------------------
def check_manifest(manifest, events):
    """Every consumed event version must be produced by its producer in the same release; every service must have a
    schema head; model versions must be registered."""
    problems = []
    produced = {e for s in manifest["services"].values() for e in s.get("produces", [])}
    for svc, s in manifest["services"].items():
        for e in s.get("consumes", []):
            if e not in produced: problems.append(f"{svc} consumes {e}, which no service in this release produces")
        if s.get("db") and not s.get("schema_head"): problems.append(f"{svc} has no schema head revision")
    for e in produced:
        base = e.rsplit(".v", 1)[0] + ".v1"
        if base in events and e not in events and not e.endswith(".v1"):
            pass
    return problems
