"""Test helpers shared by every service: throwaway migrated databases, signing keys and access tokens.

Integration tests need PostgreSQL with PostGIS and pgvector: AGN_TEST_PG (default: the tools/dev-pg.sh server).
"""
import base64
import contextlib
import os
import subprocess
import time
import uuid
from collections.abc import Iterator

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agn_common.auth import JwksCache, TokenVerifier
from agn_common.ids import uuid7
from agn_common.migrate import upgrade

PG_ADMIN = os.environ.get("AGN_TEST_PG", "postgresql://localhost:5434/postgres")
ISSUER, AUDIENCE = "https://identity.agronova.local", "agronova-api"


@contextlib.contextmanager
def migrated_database(service_dir, prefix: str = "agn_t") -> Iterator[str]:
    """Create a database, run the service's migrations, yield a postgresql:// URL, drop it afterwards."""
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    base = PG_ADMIN.rsplit("/", 1)[0]
    subprocess.run(["psql", PG_ADMIN, "-qc", f"CREATE DATABASE {name}"], check=True)
    url = f"{base}/{name}"
    try:
        upgrade(service_dir, async_url(url))
        yield url
    finally:
        subprocess.run(["psql", PG_ADMIN, "-qc", f"DROP DATABASE {name} WITH (FORCE)"], check=True)


def async_url(url: str) -> str:
    return url.replace("postgresql://", "postgresql+asyncpg://")


class TestKeys:
    """An Ed25519 key with a matching verifier, to mint access tokens the way identity-service does."""

    def __init__(self, kid: str = "test-1") -> None:
        self.kid = kid
        self.private = Ed25519PrivateKey.generate()
        raw = self.private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.jwks = {"keys": [{"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": kid,
                               "x": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}]}

    def verifier(self, redis=None) -> TokenVerifier:
        cache = JwksCache()
        cache.set_keys(self.jwks)
        return TokenVerifier(cache, ISSUER, AUDIENCE, redis=redis)

    def token(self, user_id: str | None = None, roles=("farmer",), ttl: int = 900) -> str:
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": user_id or str(uuid7()), "roles": list(roles),
                  "sid": str(uuid7()), "iat": now, "nbf": now, "exp": now + ttl, "jti": uuid.uuid4().hex}
        return jwt.encode(claims, self.private, algorithm="EdDSA", headers={"kid": self.kid, "typ": "at+jwt"})

    def headers(self, user_id: str | None = None, roles=("farmer",)) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(user_id, roles)}"}
