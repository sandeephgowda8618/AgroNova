"""Runs every AGN-DOC-10 query with EXPLAIN (ANALYZE) against the seeded validation databases.
Writes query_results.json used by doc10. Write queries run inside a transaction that is rolled back."""
import json, subprocess, re, sys
from queries import Q
import datamodel as dm
from registry import SERVICES

PSQL = ["psql", "-h", "/tmp", "-p", "5499", "-U", "postgres", "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1"]


def walk(plan, acc):
    if isinstance(plan, dict):
        if "Index Name" in plan: acc["idx"].add(plan["Index Name"])
        for a in plan.get("Conflict Arbiter Indexes", []): acc["idx"].add(a)
        if plan.get("Node Type") == "Seq Scan": acc["seq"].add(plan.get("Relation Name"))
        if "Relation Name" in plan and "Index Name" in plan: acc["rel_idx"].add(plan["Relation Name"])
        for v in plan.values(): walk(v, acc)
    elif isinstance(plan, list):
        for v in plan: walk(v, acc)


def owner_table(ix):
    for t, lst in dm.INDEXES.items():
        if any(f"ix_{t}_{s}" == ix for s, *_ in lst): return t
    m = re.match(r"(?:pk|uq)_([a-z_]+?)(?:_\d+|_[a-z0-9_]+)?$", ix)
    for t in sorted(dm.T, key=len, reverse=True):
        if ix.startswith(f"pk_{t}") or ix.startswith(f"uq_{t}"): return t
    return None


results = {}
for x in Q:
    db = SERVICES[x["svc"]][1]
    if x["spatial"]:
        results[x["id"]] = dict(status="not run (needs PostGIS)", used=[], ms=None, ok=None)
        continue
    script = ["BEGIN;"]
    for i, (sql, params) in enumerate(zip(x["sql"], x["params"])):
        script.append(f"PREPARE p{i} AS {sql};")
        vals = []
        for pe in params:
            if "SELECT" in pe:   # EXECUTE cannot take subqueries: resolve to a literal first
                v = subprocess.run(PSQL + ["-d", db, "-c", f"SELECT quote_literal(({pe})::text)"], capture_output=True, text=True).stdout.strip()
                vals.append(v or "NULL")
            else:
                vals.append(pe)
        args = f"({', '.join(vals)})" if vals else ""
        script.append(f"EXPLAIN (ANALYZE, FORMAT JSON) EXECUTE p{i}{args};")
    script.append("ROLLBACK;")
    r = subprocess.run(PSQL + ["-d", db], input="\n".join(script), capture_output=True, text=True)
    if r.returncode != 0:
        results[x["id"]] = dict(status="ERROR", error=r.stderr.strip()[:400], used=[], ms=None, ok=False)
        continue
    plans = re.findall(r"^\[.*?^\]$", r.stdout, flags=re.S | re.M)
    acc = dict(idx=set(), seq=set(), rel_idx=set()); ms = 0.0
    for p in plans:
        j = json.loads(p)
        walk(j, acc)
        ms += j[0].get("Execution Time", 0)
    ok = True; missing = []
    for e in x["expect"]:
        alts = e.split("|")
        hit = any(a in acc["idx"] for a in alts)
        t = owner_table(alts[0])
        if not hit and t in dm.PARTITIONS:   # partition-level index names
            hit = any(rn.startswith(t + "_") for rn in acc["rel_idx"]) or any(i.startswith(t + "_") for i in acc["idx"])
        if not hit: ok = False; missing.append(e)
    used = sorted(acc["idx"])
    results[x["id"]] = dict(status="ok" if ok else "index not used", used=used, seq=sorted(s for s in acc["seq"] if s), ms=round(ms, 2), ok=ok, missing=missing)

json.dump(results, open("query_results.json", "w"), indent=1)
bad = 0
for k, v in results.items():
    flag = "PASS" if v["ok"] else ("SKIP" if v["ok"] is None else "FAIL")
    bad += v["ok"] is False
    print(f"{flag} {k:10} {str(v.get('ms')):>8} ms  used={','.join(v['used'])[:90]}  {v.get('missing') or ''} {v.get('error', '')[:200]}")
print(f"\n{sum(1 for v in results.values() if v['ok'])} pass, {bad} fail, {sum(1 for v in results.values() if v['ok'] is None)} skipped")
sys.exit(1 if bad else 0)
