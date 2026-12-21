import os
import pathlib
import subprocess
import uuid

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.migrate import upgrade
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]
PG_ADMIN = os.environ.get("AGN_TEST_PG", "postgresql://localhost/postgres")


@pytest.fixture
def db_url():
    name = f"agn_idn_{uuid.uuid4().hex[:8]}"
    base = PG_ADMIN.rsplit("/", 1)[0]
    subprocess.run(["psql", PG_ADMIN, "-qc", f"CREATE DATABASE {name}"], check=True)
    url = f"{base}/{name}"
    upgrade(SERVICE_DIR, url.replace("postgresql://", "postgresql+asyncpg://"))
    yield url
    subprocess.run(["psql", PG_ADMIN, "-qc", f"DROP DATABASE {name} WITH (FORCE)"], check=True)


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def client(db_url, tmp_path):
    from app.mailer import Mailer
    from app.main import build
    from app.settings import IdentitySettings

    settings = IdentitySettings(
        database_url=db_url.replace("postgresql://", "postgresql+asyncpg://"), signing_key_dir=str(tmp_path / "keys"),
        kafka_enabled=False, log_json=False, bootstrap_admin_email="admin@agronova.local",
        bootstrap_admin_password="Krishi-control-2026")
    app = build(settings)
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()

    class NoSmtp(Mailer):
        def _send(self, msg):
            pass

    app.state.mailer = NoSmtp("localhost", 1, "x@y")
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
