import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_ast") as url:
        yield url


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def keys():
    return TestKeys()




@pytest.fixture
def client(db_url, keys, tmp_path):
    from app.main import build
    from app.settings import AssistantSettings

    app = build(AssistantSettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False,
                                    environment="test"))
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = keys.verifier()
    from tests.fakes import FakeClients
    app.state.assistant_clients = FakeClients()
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
