"""BR-PLT-001 platform rate limits as the gateway enforces them (infrastructure/kong/kong.yml, from tools/gen_kong.py).

Kong's rate-limiting plugin admits a request while the window count is at most the limit, so `minute: 120` allows
the 120th request and refuses the 121st with 429 and Retry-After (TC-PLT-001/002), and `minute: 30` does the same at
30/31 (TC-PLT-003/004). The live behaviour is exercised in the infra profile (AGN-DOC-22 TS-04); here the
configuration is checked against the rule and the authorization matrix.
"""
import json
import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
KONG = yaml.safe_load((ROOT / "infrastructure/kong/kong.yml").read_text())
MATRIX = json.loads((ROOT / "contracts/authz_matrix.json").read_text())


def limits(plugins):
    return [p["config"] for p in plugins or [] if p["name"] == "rate-limiting"]


def test_authenticated_users_get_120_per_minute():  # BR-PLT-001, TC-PLT-001, TC-PLT-002
    (cfg,) = limits(KONG["plugins"])
    assert cfg["minute"] == 120 and cfg["limit_by"] == "header" and cfg["header_name"] == "Authorization"
    assert cfg["policy"] == "redis"  # shared across gateway workers, so the count is per user, not per worker
    exposed = next(p for p in KONG["plugins"] if p["name"] == "cors")["config"]["exposed_headers"]
    assert "Retry-After" in exposed


def test_unauthenticated_endpoints_get_30_per_minute_per_ip():  # BR-PLT-001, TC-PLT-003, TC-PLT-004
    public = {k.split(" ", 1)[1] for k, roles in MATRIX.items() if roles["ANON"]}
    routed = {}
    for svc in KONG["services"]:
        for route in svc["routes"]:
            for cfg in limits(route.get("plugins")):
                assert cfg == {"minute": 30, "limit_by": "ip", "policy": "redis",
                               "redis": {"host": "redis", "database": 1}}
                routed.update(dict.fromkeys(route["paths"], svc["name"]))
    assert set(routed) == public  # every anonymous endpoint, and nothing that needs a token
    assert routed["/api/v1/catalogue/crops"] == "profile-service" and routed["/api/v1/auth/login"] == "identity-service"
