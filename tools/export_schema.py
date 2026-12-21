"""Export the canonical AGN-DOC-09 DDL (from docs/reference/generator/) into per-service SQL files.

Usage: python tools/export_schema.py  -> writes services/<name>/migrations/sql/0001_initial.sql
Only the constants and DDL functions of doc09_relational are loaded; its PDF code is skipped.
"""
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
GEN = ROOT / "docs" / "reference" / "generator"
sys.path.insert(0, str(GEN))


def _load_ddl_module() -> types.ModuleType:
    """Load only constants and DDL functions from doc09_relational, skipping its PDF-building code."""
    import ast

    src = (GEN / "doc09_relational.py").read_text()
    tree = ast.parse(src)
    keep = []
    for node in tree.body:
        if isinstance(node, ast.Import | ast.FunctionDef):
            keep.append(node)
        elif isinstance(node, ast.ImportFrom) and node.module != "agn_style":
            keep.append(node)
        elif isinstance(node, ast.Assign) and all(
            isinstance(t, ast.Name) and t.id.isupper() and t.id not in {"OUT", "MAIN"} for t in node.targets
        ):
            keep.append(node)
    mod = types.ModuleType("doc09_ddl")
    exec(compile(ast.Module(body=keep, type_ignores=[]), "doc09_relational.py", "exec"), mod.__dict__)
    return mod

import datamodel as dm  # noqa: E402
from registry import SERVICES  # noqa: E402

d9 = _load_ddl_module()

PRELUDE = """CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
"""


def render(svc: str) -> str:
    sql = [f"-- Generated from AGN-DOC-09 for {svc} ({SERVICES[svc][0]}). Do not edit by hand.\n"]
    sql += [f"CREATE EXTENSION IF NOT EXISTS {e};\n" for e in d9.db_ext(svc)]
    sql.append(PRELUDE)
    for e in d9.db_enums(svc):
        vals = ", ".join("'" + v + "'" for v in dm.ENUMS[e])
        sql.append(f"CREATE TYPE {e} AS ENUM ({vals});\n")
    for t in d9.db_tables(svc):
        sql.append(d9.ddl(t) + "\n")
        if t in dm.PARTITIONS:
            sql.append(f"CREATE TABLE {t}_default PARTITION OF {t} DEFAULT;\n")
    return "".join(sql)


if __name__ == "__main__":
    for svc in dm.DB_SERVICES:
        name = SERVICES[svc][0]
        out = ROOT / "services" / name / "migrations" / "sql" / "0001_initial.sql"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render(svc))
        print(f"{svc} {name:26} db={SERVICES[svc][1]:18} tables={len(d9.db_tables(svc)):>3} -> {out.relative_to(ROOT)}")
