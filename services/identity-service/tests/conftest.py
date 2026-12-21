import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_idn") as url:
        yield url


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
        database_url=async_url(db_url), signing_key_dir=str(tmp_path / "keys"), kafka_enabled=False, log_json=False,
        bootstrap_admin_email="admin@agronova.local", bootstrap_admin_password="Krishi-control-2026")
    app = build(settings)
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()

    class NoSmtp(Mailer):
        def _send(self, msg):
            pass

    app.state.mailer = NoSmtp("localhost", 1, "x@y")
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
