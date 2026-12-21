"""NFR-PLT-MNT-004 (AGN-DOC-21 §6, §8): every service's migrations round-trip upgrade → downgrade → upgrade, step
by step, and leave the same schema; and they pass the migration linter."""
import pathlib

import pytest
from agn_common.migrate import downgrade, upgrade
from agn_common.testing import PG_ADMIN, async_url, migrated_database

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICES = sorted(p.parent.parent for p in ROOT.glob("services/*/migrations/versions"))


CATALOG = """
SELECT 'column', table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable || ' ' ||
       coalesce(column_default, '') FROM information_schema.columns WHERE table_schema = 'public'
UNION ALL SELECT 'index', indexdef FROM pg_indexes WHERE schemaname = 'public'
UNION ALL SELECT 'constraint', conrelid::regclass || ' ' || conname || ' ' || pg_get_constraintdef(oid)
       FROM pg_constraint WHERE connamespace = 'public'::regnamespace
UNION ALL SELECT 'enum', t.typname || ' ' || string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)
       FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid GROUP BY t.typname
UNION ALL SELECT 'trigger', tgrelid::regclass || ' ' || tgname FROM pg_trigger WHERE NOT tgisinternal
"""


def schema(url: str) -> list[tuple[str, str]]:
    """The schema as the catalogs describe it, without alembic_version (comparable across client versions)."""
    import psycopg
    with psycopg.connect(url) as conn:
        rows = conn.execute(CATALOG).fetchall()
    return sorted(r for r in rows if "alembic_version" not in r[1])


@pytest.mark.parametrize("service", SERVICES, ids=lambda p: p.name)
def test_round_trip(service):
    revisions = sorted(p.stem.split("_")[0] for p in (service / "migrations/versions").glob("*.py"))
    with migrated_database(service, prefix="agn_rt") as url:
        head = schema(url)
        for target in [*reversed(revisions[:-1]), "base"]:  # one step down at a time, to the empty database
            downgrade(service, async_url(url), target)
        upgrade(service, async_url(url))
        assert schema(url) == head


def test_linter_has_no_findings():  # AGN-DOC-21 §8, ML-01 … ML-07
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import release
    assert release.lint_all() == []
    assert PG_ADMIN  # the round trip above uses the same server as every service suite
