"""Run a service's migrations: python -m agn_common.migrate <service_dir> [upgrade|downgrade] [target].

Revisions live in <service_dir>/migrations/versions; the Alembic environment is shared (agn_common/alembic_env).
The database URL comes from AGN_DATABASE_URL (asyncpg URLs are converted to psycopg for Alembic).
"""
import os
import pathlib
import sys

from alembic import command
from alembic.config import Config

ENV_DIR = pathlib.Path(__file__).parent / "alembic_env"


def sync_url(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql+psycopg://")


def config(service_dir: str | os.PathLike, url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(ENV_DIR))
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("version_locations", str(pathlib.Path(service_dir) / "migrations" / "versions"))
    cfg.set_main_option("sqlalchemy.url", sync_url(url))
    return cfg


def sql_file(revision_file: str, name: str) -> str:
    """Read SQL shipped next to the versions folder (migrations/sql/<name>)."""
    return (pathlib.Path(revision_file).parents[1] / "sql" / name).read_text()


def drop_all_sql() -> str:
    """Drop every table, type and function in public except Alembic's version table and extension objects."""
    return """
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'
           AND tablename NOT IN (SELECT inhrelid::regclass::text FROM pg_inherits)
           AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = to_regclass(format('public.%I', tablename))
                           AND d.deptype = 'e') LOOP  -- keep extension tables such as PostGIS spatial_ref_sys
    EXECUTE format('DROP TABLE IF EXISTS %I CASCADE', r.tablename);
  END LOOP;
  FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
           WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP
    EXECUTE format('DROP TYPE IF EXISTS %I CASCADE', r.typname);
  END LOOP;
  DROP FUNCTION IF EXISTS set_updated_at() CASCADE;
END $$;"""


def upgrade(service_dir, url: str, target: str = "head") -> None:
    command.upgrade(config(service_dir, url), target)


def downgrade(service_dir, url: str, target: str = "base") -> None:
    command.downgrade(config(service_dir, url), target)


if __name__ == "__main__":
    svc_dir, action = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "upgrade")
    tgt = sys.argv[3] if len(sys.argv) > 3 else ("head" if action == "upgrade" else "base")
    db_url = os.environ["AGN_DATABASE_URL"]
    (upgrade if action == "upgrade" else downgrade)(svc_dir, db_url, tgt)
