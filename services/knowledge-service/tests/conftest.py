import os
import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_kno") as url:
        yield url


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def keys():
    return TestKeys()




@pytest.fixture
def client(db_url, keys):
    from app.main import build
    from app.settings import KnowledgeSettings

    app = build(KnowledgeSettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False, grpc_port=None,
                                    reindex_enabled=False, environment="test",
                                    model_store=os.environ.get("AGN_TEST_MODEL_STORE", "/nonexistent")))
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = keys.verifier()
    with TestClient(app) as c:
        c.app_state = app.state
        app.state.media = {}

        async def fetch(media_id):
            return app.state.media[media_id]
        app.state.knowledge.fetch_media = fetch
        yield c
