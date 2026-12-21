import base64
import os
import subprocess
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PG_ADMIN = os.environ.get("AGN_TEST_PG", "postgresql://localhost:5434/postgres")


@pytest.fixture
def signing_key():
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    jwk = {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": "test-1",
           "x": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}
    return key, {"keys": [jwk]}


@pytest.fixture
def identity_db():
    """A throwaway database with the real identity-service schema (has outbox_events and processed_events)."""
    name = f"agn_t_{uuid.uuid4().hex[:8]}"
    subprocess.run(["psql", PG_ADMIN, "-qc", f"CREATE DATABASE {name}"], check=True)
    sql = os.path.join(ROOT, "services", "identity-service", "migrations", "sql", "0001_initial.sql")
    base = PG_ADMIN.rsplit("/", 1)[0]
    subprocess.run(["psql", f"{base}/{name}", "-q", "-v", "ON_ERROR_STOP=1", "-f", sql], check=True,
                   capture_output=True)
    yield f"{base.replace('postgresql://', 'postgresql+asyncpg://')}/{name}"
    subprocess.run(["psql", PG_ADMIN, "-qc", f"DROP DATABASE {name} WITH (FORCE)"], check=True)
