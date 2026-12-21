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


# ---------------------------------------------------------------- TS-03 authorization matrix (AGN-DOC-20, AGN-DOC-22 §6)
MATRIX_ROLES = ("ANON", "FARMER", "EXPERT", "DEALER", "MODERATOR", "ADMIN")
DENIED = {401, 403, 404}
OWN_CREDENTIAL = {"POST /api/v1/auth/refresh"}  # public, but checks a refresh token of its own


def load_authz_matrix() -> dict[str, dict[str, bool]]:
    import json
    import pathlib
    path = pathlib.Path(os.environ.get("AGN_AUTHZ_MATRIX", pathlib.Path(__file__).resolve().parents[4]
                                       / "contracts" / "authz_matrix.json"))
    return json.loads(path.read_text())


def api_routes(app) -> list[str]:
    """'METHOD /path' for the public API of one app, from its OpenAPI document (FastAPI nests included routers, so
    app.routes is not flat). WebSockets are not in OpenAPI: they authenticate in-band."""
    methods = {"get", "post", "put", "patch", "delete"}
    return sorted(f"{m.upper()} {path}" for path, ops in app.openapi()["paths"].items()
                  if path.startswith("/api/v1/") for m in ops if m in methods)


def check_authz_matrix(client, keys: TestKeys) -> dict[str, int]:
    """Every endpoint of the app × the six roles of AGN-DOC-20. A role the matrix denies must get 401 (anonymous),
    403 or 404, never a 2xx and never a validation error that would reveal the route accepts it. An allowed role must
    get past authorization (anything but 401 and 403; random ids then give 404). Returns counts for the report."""
    import re
    import uuid as _uuid
    matrix = load_authz_matrix()
    norm = lambda k: re.sub(r"\{[^}]+\}", "{}", k)  # noqa: E731  the matrix and the code name parameters differently
    matrix = {norm(k): v for k, v in matrix.items()}
    routes = api_routes(client.app)
    unknown = sorted(r for r in routes if norm(r) not in matrix)
    assert not unknown, f"endpoints missing from contracts/authz_matrix.json: {unknown}"
    failures, cases = [], 0
    for key in routes:
        method, path = key.split(" ", 1)
        url = re.sub(r"\{[^}]+\}", lambda _: str(_uuid.uuid4()), path)
        for role in MATRIX_ROLES:
            headers = {} if role == "ANON" else keys.headers(roles=(role.lower(),))
            body = {} if method in ("POST", "PUT", "PATCH") else None
            r = client.request(method, url, headers=headers, json=body)
            cases += 1
            allowed = matrix[norm(key)][role]
            if key in OWN_CREDENTIAL and r.status_code == 401:
                continue  # authenticates with the credential in its body, which a random request does not carry
            if role == "ANON" and not allowed and r.status_code != 401:
                failures.append(f"{key} {role}: {r.status_code}, expected 401")
            elif not allowed and r.status_code not in DENIED:
                failures.append(f"{key} {role}: {r.status_code}, expected 401/403/404")
            elif allowed and r.status_code in (401, 403):
                failures.append(f"{key} {role}: {r.status_code}, expected to pass authorization")
    assert cases > 0, "no endpoints found: the check would pass vacuously"
    assert not failures, f"{len(failures)} of {cases} cases fail:\n" + "\n".join(failures)
    return {"endpoints": len(routes), "cases": cases}
