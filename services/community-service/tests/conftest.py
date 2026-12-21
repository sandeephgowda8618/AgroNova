import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_com") as url:
        yield url


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def keys():
    return TestKeys()


class FakeTranslator:
    def __init__(self) -> None:
        self.calls = 0
        self.down = False

    async def __call__(self, text: str, source: str, target: str):
        if self.down:
            raise ConnectionError("speech-language-service unavailable")
        self.calls += 1
        return f"[{target}] {text}", "indictrans2-test", False


@pytest.fixture
def client(db_url, keys):
    from app.main import build
    from app.settings import CommunitySettings

    app = build(CommunitySettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False))
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = keys.verifier()
    app.state.translator = FakeTranslator()
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
