# ADR-019 — Token verification at the gateway with Kong OSS

- Status: Accepted · Date: 2026-12-21 · Relates to: ADR-003 (Kong DB-less), AGN-DOC-20 §4.2, BR-PLT-001

## Context
AGN-DOC-20 §4.2 fixes access tokens as EdDSA (Ed25519) JWTs and says the gateway verifies them against the JWKS
(API-02-007), and services verify again with the same library. The Kong OSS `jwt` plugin does not support EdDSA,
and the OpenID Connect plugin that does is Enterprise-only (C-06: open-source tooling only).

## Decision
Kong handles routing, `X-Request-ID` (correlation-id plugin), body-size limits, CORS, Prometheus metrics and the
BR-PLT-001 rate limits (per IP on `/api/v1/auth`, per `Authorization` header elsewhere, Redis-backed).
Signature, audience, expiry and revocation checks (`agn:identity:revoked:*`) run in every service through
`agn_common.auth.TokenVerifier`, which was already required as the second verification step.

## Consequences
- No security gap: every protected endpoint rejects bad tokens; only the gateway-side early rejection is lost.
- Per-user rate limiting keys on the raw header, so a forged token gets its own bucket, but it is still rejected
  by the service, and the per-IP limit still applies to unauthenticated routes.
- Revisit if a maintained open-source EdDSA JWT plugin for Kong becomes available (custom Lua plugin is the fallback).
