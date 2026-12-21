import pathlib

import fakeredis.aioredis
import psycopg
import pytest
from agn_common.testing import TestKeys, async_url, migrated_database
from fastapi.testclient import TestClient

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url():
    with migrated_database(SERVICE_DIR, "agn_msg") as url:
        yield url


@pytest.fixture
def db(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def keys():
    return TestKeys()


class FakeSpeech:
    def __init__(self) -> None:
        self.transcribed: list[str] = []

    async def transcribe(self, media_id: str):
        self.transcribed.append(media_id)
        return "ಎಲೆಗಳಲ್ಲಿ ಕಂದು ಕಲೆಗಳು", "kn", 0.91

    async def translate(self, text: str, source: str, target: str):
        return f"[{target}] {text}", "indictrans2-test", False


@pytest.fixture
def client(db_url, keys):
    from app.main import build
    from app.settings import MessagingSettings

    app = build(MessagingSettings(database_url=async_url(db_url), kafka_enabled=False, log_json=False, grpc_port=None,
                                  ping_interval_s=3600))
    server = fakeredis.FakeServer()
    app.state.redis = fakeredis.aioredis.FakeRedis(server=server)
    app.state.redis_rl = fakeredis.aioredis.FakeRedis(server=server, db=1)
    app.state.token_verifier = keys.verifier()
    speech = FakeSpeech()
    app.state.transcriber, app.state.translator = speech.transcribe, speech.translate
    app.state.signer = None
    with TestClient(app) as c:
        c.app_state = app.state
        c.speech = speech
        yield c
