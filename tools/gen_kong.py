"""Generate infrastructure/kong/kong.yml (Kong DB-less, ADR-003) from the route prefixes of AGN-DOC-06 §5."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROUTES = {
    "SVC-02": ["/api/v1/auth", "/api/v1/users", "/api/v1/verifications", "/api/v1/admin/verifications",
               "/api/v1/admin/users", "/api/v1/admin/audit"],
    "SVC-03": ["/api/v1/profiles", "/api/v1/catalogue"],
    "SVC-04": ["/api/v1/assistant", "/api/v1/admin/assistant"],
    "SVC-05": ["/api/v1/admin/knowledge"],
    "SVC-08": ["/api/v1/diagnoses", "/api/v1/admin/disease-models"],
    "SVC-09": ["/api/v1/prices", "/api/v1/markets", "/api/v1/commodities", "/api/v1/alerts", "/api/v1/forecasts",
               "/api/v1/admin/ingestion"],
    "SVC-10": ["/api/v1/admin/forecasting"],
    "SVC-11": ["/api/v1/posts", "/api/v1/comments", "/api/v1/votes", "/api/v1/reports", "/api/v1/moderation"],
    "SVC-12": ["/api/v1/dealers", "/api/v1/reviews"],
    "SVC-13": ["/api/v1/conversations", "/api/v1/messages", "/api/v1/blocks", "/ws"],
    "SVC-14": ["/api/v1/notifications", "/api/v1/notification-preferences"],
    "SVC-15": ["/api/v1/media"],
}
# BR-PLT-001: 30/min per IP on unauthenticated endpoints, i.e. those the AGN-DOC-20 matrix opens to ANON. They get
# their own, more specific routes (Kong matches the longest path) whose plugin replaces the global per-user limit.
IP_LIMIT = "            config: {minute: 30, limit_by: ip, policy: redis, redis: {host: redis, database: 1}}"


def public_paths() -> list[str]:
    matrix = json.loads((ROOT / "contracts" / "authz_matrix.json").read_text())
    return sorted({k.split(" ", 1)[1] for k, roles in matrix.items() if roles["ANON"]})


def main() -> None:
    services = json.loads((ROOT / "contracts" / "services.json").read_text())
    out = ["_format_version: \"3.0\"", "_transform: true", "", "services:"]
    for sid, prefixes in ROUTES.items():
        s = services[sid]
        out += [f"  - name: {s['name']}", f"    url: http://{s['name']}:{s['http_port']}",
                "    connect_timeout: 2000", "    read_timeout: 60000", "    routes:",
                f"      - name: {s['name']}-routes", "        strip_path: false", "        paths:"]
        out += [f"          - {p}" for p in prefixes]
        public = [p for p in public_paths() if any(p.startswith(x) for x in prefixes)]
        if public:
            out += [f"      - name: {s['name']}-public", "        strip_path: false", "        paths:"]
            out += [f"          - {p}" for p in public]
            out += ["        plugins:", "          - name: rate-limiting", IP_LIMIT]
    out += ["", "plugins:",
            "  - name: correlation-id",
            "    config: {header_name: X-Request-ID, generator: uuid, echo_downstream: true}",
            "  - name: request-size-limiting",
            "    config: {allowed_payload_size: 12, size_unit: megabytes}",
            "  # BR-PLT-001: 120 req/min per user. Kong OSS cannot verify EdDSA tokens, so the limit keys on the",
            "  # Authorization header; services verify the token itself (ADR-019).",
            "  - name: rate-limiting",
            "    config: {minute: 120, limit_by: header, header_name: Authorization, policy: redis,",
            "             redis: {host: redis, database: 1}, fault_tolerant: true}",
            "  - name: cors",
            "    config: {origins: [\"http://localhost:5173\"], credentials: true,",
            "             headers: [Authorization, Content-Type, Idempotency-Key, If-Match, Accept-Language, X-Request-ID],",
            "             exposed_headers: [X-Request-ID, ETag, RateLimit-Limit, RateLimit-Remaining, Retry-After]}",
            "  - name: prometheus",
            ""]
    path = ROOT / "infrastructure" / "kong" / "kong.yml"
    path.write_text("\n".join(out))
    print(f"wrote {path.relative_to(ROOT)} with {sum(map(len, ROUTES.values()))} route prefixes")


if __name__ == "__main__":
    main()
