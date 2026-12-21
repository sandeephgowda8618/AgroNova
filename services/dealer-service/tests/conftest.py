import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_dlr") as url:
        yield url


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def keys():
    return TestKeys()


class FakeMessaging:
    """HasDealerReplied stand-in: (farmer_id, dealer_user_id) pairs where the dealer has replied."""

    def __init__(self) -> None:
        self.replied: set[tuple[str, str]] = set()
        self.down = False

    async def __call__(self, farmer_id: str, dealer_user_id: str) -> bool:
        if self.down:
            raise ConnectionError("messaging-service unavailable")
        return (farmer_id, dealer_user_id) in self.replied


@pytest.fixture
def client(db_url, keys):
    from app.main import build
    from app.settings import DealerSettings

    app = build(DealerSettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False))
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = keys.verifier()
    app.state.reply_checker = FakeMessaging()
    with TestClient(app) as c:
        c.app_state = app.state
        yield c
