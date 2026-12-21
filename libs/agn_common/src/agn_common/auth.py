"""Access-token verification and role checks (AGN-DOC-20 §4.2, §5).

The gateway verifies tokens first; services verify again with the same rules: EdDSA only, kid lookup in the JWKS,
audience agronova-api, 30 s leeway, required claims. Revocation (agn:identity:revoked:*) is checked when Redis is set.
"""
import json
import time
from dataclasses import dataclass, field
from enum import StrEnum

import httpx
import jwt
from fastapi import Depends, Request

from agn_common.errors import AgnError
from agn_common.logging import user_id_var


class Role(StrEnum):
    FARMER = "farmer"
    EXPERT = "expert"
    DEALER = "dealer"
    MODERATOR = "moderator"
    ADMIN = "admin"


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]
    session_id: str
    token: str = field(repr=False, default="")

    def has(self, *roles: str) -> bool:
        return bool(self.roles & set(roles))

    @property
    def is_admin(self) -> bool:
        return Role.ADMIN in self.roles


class JwksCache:
    """Caches the JWKS for 10 minutes; refetches early on an unknown kid (key rotation)."""

    def __init__(self, url: str | None = None, path: str | None = None, ttl_s: int = 600) -> None:
        self.url, self.path, self.ttl_s = url, path, ttl_s
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched = 0.0

    def set_keys(self, jwks: dict) -> None:
        self._keys = {k["kid"]: jwt.PyJWK(k) for k in jwks.get("keys", []) if k.get("alg", "EdDSA") == "EdDSA"}
        self._fetched = time.monotonic()

    async def _load(self) -> None:
        if self.path:
            with open(self.path) as fh:
                self.set_keys(json.load(fh))
        elif self.url:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(self.url)
                resp.raise_for_status()
                self.set_keys(resp.json())

    async def get(self, kid: str) -> jwt.PyJWK | None:
        stale = time.monotonic() - self._fetched > self.ttl_s
        if stale or kid not in self._keys:
            try:
                await self._load()
            except (httpx.HTTPError, OSError) as exc:
                if not self._keys:
                    raise AgnError("PLT_SERVICE_UNAVAILABLE", "Sign-in is temporarily unavailable.") from exc
        return self._keys.get(kid)


class TokenVerifier:
    def __init__(self, jwks: JwksCache, issuer: str, audience: str, leeway_s: int = 30, redis=None) -> None:
        self.jwks, self.issuer, self.audience, self.leeway_s, self.redis = jwks, issuer, audience, leeway_s, redis

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise AgnError("PLT_UNAUTHENTICATED") from exc
        if header.get("alg") != "EdDSA":
            raise AgnError("PLT_UNAUTHENTICATED")
        key = await self.jwks.get(header.get("kid", ""))
        if key is None:
            raise AgnError("PLT_UNAUTHENTICATED")
        try:
            claims = jwt.decode(
                token, key.key, algorithms=["EdDSA"], audience=self.audience, issuer=self.issuer,
                leeway=self.leeway_s, options={"require": ["exp", "iat", "sub", "sid", "aud", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AgnError("IDN_TOKEN_EXPIRED", "Your session has expired. Please sign in again.",
                           http_status=401, rule="BR-IDN-003") from exc
        except jwt.InvalidTokenError as exc:
            raise AgnError("PLT_UNAUTHENTICATED") from exc
        if self.redis is not None:
            try:
                revoked = await self.redis.exists(
                    f"agn:identity:revoked:user:{claims['sub']}", f"agn:identity:revoked:sid:{claims['sid']}")
            except Exception:  # Redis down: signature still checked; window bounded to 15 min (AGN-DOC-20 §4.4)
                revoked = 0
            if revoked:
                raise AgnError("PLT_UNAUTHENTICATED")
        return Principal(claims["sub"], frozenset(r.lower() for r in claims.get("roles", [])), claims["sid"], token)


def _bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


async def optional_principal(request: Request) -> Principal | None:
    token = _bearer(request)
    if token is None:
        return None
    verifier: TokenVerifier = request.app.state.token_verifier
    principal = await verifier.verify(token)
    user_id_var.set(principal.user_id)
    return principal


async def current_principal(principal: Principal | None = Depends(optional_principal)) -> Principal:
    if principal is None:
        raise AgnError("PLT_UNAUTHENTICATED")
    return principal


def require_roles(*roles: str):
    """Dependency: caller must hold one of the named roles. Administrators may call every User endpoint (AGN-DOC-06
    §5), which `current_principal` already allows, but a named-role endpoint admits them only when it names "admin"
    (AGN-DOC-20 §5.1 matrix: e.g. farmer-only alerts, expert-only corrections, moderator-only queue)."""

    async def _check(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.has(*roles):
            raise AgnError("PLT_FORBIDDEN")
        return principal

    return _check
