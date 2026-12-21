import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_fct") as url:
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
    from app.settings import ForecastSettings

    app = build(ForecastSettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False, grpc_port=None,
                                  model_store=str(tmp_path / "models"), environment="test",
                                  training_enabled=False, chronos_enabled=False, monthly_prices=False))
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = keys.verifier()
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
