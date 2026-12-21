"""Executes the AGN-DOC-09 DDL against a real PostgreSQL 16 server.
PostGIS is substituted when not installed: geography -> bytea, GiST indexes skipped. pgvector is real (built from source)."""
import subprocess, sys, re
import doc09_relational as d9, datamodel as dm
from registry import SERVICES
PSQL = ["psql", "-h", "/tmp", "-p", "5499", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-q"]
FN = d9.__dict__  # reuse generators

def sub(sql):
    out = []
    for line in sql.split("\n"):
        if re.search(r"CREATE EXTENSION IF NOT EXISTS postgis", line): continue
        if re.search(r"USING gist", line): continue
        line = line.replace("geography(Point,4326)", "bytea")
        out.append(line)
    return "\n".join(out)

fails = 0
for s in dm.DB_SERVICES:
    db = SERVICES[s][1]
    subprocess.run(PSQL + ["-c", f"DROP DATABASE IF EXISTS {db}"], check=True)
    subprocess.run(PSQL + ["-c", f"CREATE DATABASE {db}"], check=True)
    sql = """CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;\n"""
    sql += "".join(f"CREATE EXTENSION IF NOT EXISTS {e};\n" for e in d9.db_ext(s))
    for e in d9.db_enums(s):
        sql += f"CREATE TYPE {e} AS ENUM ({', '.join(repr(v) for v in dm.ENUMS[e])});\n"
    for t in d9.db_tables(s):
        sql += d9.ddl(t) + "\n"
        if t in dm.PARTITIONS:
            sql += f"CREATE TABLE {t}_default PARTITION OF {t} DEFAULT;\n"
    r = subprocess.run(PSQL + ["-d", db], input=sub(sql), capture_output=True, text=True)
    n = subprocess.run(PSQL + ["-d", db, "-tAc", "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'"], capture_output=True, text=True).stdout.strip()
    ni = subprocess.run(PSQL + ["-d", db, "-tAc", "select count(*) from pg_indexes where schemaname='public'"], capture_output=True, text=True).stdout.strip()
    ok = r.returncode == 0
    fails += not ok
    print(f"{'OK  ' if ok else 'FAIL'} {db:18} tables={n:>3} indexes={ni:>3} {r.stderr.strip()[:300]}")
sys.exit(1 if fails else 0)
