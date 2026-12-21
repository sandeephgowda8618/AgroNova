"""Access tokens (EdDSA JWT, 15 min) and opaque refresh / reset tokens stored as SHA-256 hashes (AGN-DOC-20 §4)."""
import hashlib
import secrets
import time
import uuid

import jwt

from app.keys import KeyRing


def issue_access_token(keys: KeyRing, *, issuer: str, audience: str, user_id: str, roles: list[str],
                       session_id: str, ttl_s: int) -> str:
    now = int(time.time())
    claims = {"iss": issuer, "aud": audience, "sub": user_id, "roles": sorted(r.lower() for r in roles),
              "sid": session_id, "iat": now, "nbf": now, "exp": now + ttl_s, "jti": uuid.uuid4().hex}
    k = keys.active
    return jwt.encode(claims, k.private, algorithm="EdDSA", headers={"kid": k.kid, "typ": "at+jwt"})


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
