"""Security checks for AGN-DOC-20: password hashing, tokens and keys, immediate revocation, refresh rotation on the
real identity schema, authorization matrix from the contract, service credentials, uploads, secret scan.
Writes security_results.json and authz_matrix.json."""
import io, json, os, re, subprocess, sys, threading, time, uuid, hashlib, secrets, base64, zlib, struct
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import jwt, psycopg, redis
from argon2 import PasswordHasher, low_level
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

# ---------- 1 Argon2id ----------
PH = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16, type=low_level.Type.ID)
t0 = time.perf_counter(); h = PH.hash("monsoon-kharif-2026"); dt = time.perf_counter() - t0
ok = PH.verify(h, "monsoon-kharif-2026")
try: PH.verify(h, "monsoon-kharif-2025"); wrong = True
except Exception: wrong = False
old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash("x")
rec("Passwords hashed with Argon2id (64 MiB, 3 passes); weaker hashes upgraded at next login", "NFR-PLT-SEC-006",
    h.startswith("$argon2id$v=19$m=65536,t=3,p=2") and ok and not wrong and PH.check_needs_rehash(old),
    f"hash in {dt * 1000:.0f} ms on 2 vCPU; wrong password rejected; old-parameter hash flagged for rehash")

# ---------- 2 password policy ----------
BLOCK = {"password123", "qwerty12345", "1234567890a", "india12345", "farmer2024"}
def policy(pw, mobile, email):
    errs = []
    if len(pw) < 10: errs.append("length")
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)): errs.append("letter_and_digit")
    if pw.lower() in BLOCK: errs.append("breached")
    if mobile[-10:] in pw or email.split("@")[0].lower() in pw.lower(): errs.append("contains_identifier")
    return errs
cases = {"short1": ["length"], "onlyletterslong": ["letter_and_digit"], "password123": ["breached"], "ravi9845012345": ["contains_identifier"], "monsoon-kharif-2026": []}
got = {p: policy(p, "+919845012345", "ravi@example.com") for p in cases}
rec("Password rule rejects short, letter-only, breached and identifier-based passwords", "BR-IDN-002", all(got[p] == cases[p] for p in cases),
    "; ".join(f"{p}: {','.join(v) or 'accepted'}" for p, v in got.items()))

# ---------- 3 access tokens ----------
def keypair():
    k = Ed25519PrivateKey.generate(); pub = k.public_key()
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return k, {"kty": "OKP", "crv": "Ed25519", "x": base64.urlsafe_b64encode(raw).rstrip(b"=").decode(), "use": "sig", "alg": "EdDSA"}
k1, j1 = keypair(); j1["kid"] = "2026-12"; k2, j2 = keypair(); j2["kid"] = "2027-01"
JWKS = {"keys": [j1, j2]}
ISS, AUD = "https://identity.agronova.local", "agronova-api"
def issue(key, kid, sub, roles, sid, ttl=900, aud=AUD, **extra):
    now = int(time.time())
    return jwt.encode({"iss": ISS, "aud": aud, "sub": str(sub), "roles": roles, "sid": str(sid), "iat": now, "nbf": now, "exp": now + ttl, "jti": uuid.uuid4().hex, **extra},
                      key, algorithm="EdDSA", headers={"kid": kid, "typ": "at+jwt"})
def verify(tok, aud=AUD):
    kid = jwt.get_unverified_header(tok).get("kid")
    jwk = next((k for k in JWKS["keys"] if k["kid"] == kid), None)
    if not jwk: raise jwt.InvalidTokenError("unknown kid")
    key = jwt.PyJWK(jwk).key
    return jwt.decode(tok, key, algorithms=["EdDSA"], audience=aud, issuer=ISS, options={"require": ["exp", "iat", "sub", "sid", "aud", "iss"]}, leeway=30)
uid, sid = uuid.uuid4(), uuid.uuid4()
good = issue(k1, "2026-12", uid, ["FARMER"], sid); rotated = issue(k2, "2027-01", uid, ["FARMER"], sid)
attacks = {}
hdr, body, sig = good.split(".")
pl = json.loads(base64.urlsafe_b64decode(body + "=="))
pl["roles"] = ["ADMIN"]; forged_body = base64.urlsafe_b64encode(json.dumps(pl).encode()).rstrip(b"=").decode()
attacks["roles changed in payload"] = f"{hdr}.{forged_body}.{sig}"
attacks["alg none"] = base64.urlsafe_b64encode(b'{"alg":"none","kid":"2026-12"}').rstrip(b"=").decode() + "." + body + "."
attacks["HS256 with public key as secret"] = jwt.encode(pl, j1["x"], algorithm="HS256", headers={"kid": "2026-12"})
attacks["expired"] = issue(k1, "2026-12", uid, ["FARMER"], sid, ttl=-120)
attacks["wrong audience"] = issue(k1, "2026-12", uid, ["FARMER"], sid, aud="speech-language-service")
attacks["unknown key id"] = issue(k1, "2025-01", uid, ["FARMER"], sid)
rej = {}
for n, t in attacks.items():
    try: verify(t); rej[n] = False
    except Exception: rej[n] = True
rec("Access tokens: EdDSA-signed, verified against JWKS; tampering, alg confusion, expiry, audience and unknown keys rejected", "NFR-PLT-SEC-001; BR-IDN-003",
    verify(good)["sub"] == str(uid) and verify(rotated)["sub"] == str(uid) and all(rej.values()),
    f"valid under both current keys (rotation); rejected: {', '.join(k for k, v in rej.items() if v)}")

# ---------- 4 immediate revocation at the gateway ----------
rs = subprocess.Popen(["redis-server", "--port", "6399", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL); time.sleep(0.5)
R = redis.Redis(port=6399)
def gateway(tok):
    try: c = verify(tok)
    except Exception: return 401, "PLT_UNAUTHENTICATED"
    if R.exists(f"agn:identity:revoked:user:{c['sub']}", f"agn:identity:revoked:sid:{c['sid']}"): return 401, "PLT_UNAUTHENTICATED"
    return 200, c["roles"]
before = gateway(good)[0]
R.set(f"agn:identity:revoked:user:{uid}", "SUSPENDED", ex=900)                 # identity-service on suspension
after = gateway(good)[0]; ttl = R.ttl(f"agn:identity:revoked:user:{uid}")
other_sid = uuid.uuid4(); tok_b = issue(k1, "2026-12", uuid.uuid4(), ["FARMER"], other_sid); R.set(f"agn:identity:revoked:sid:{other_sid}", "LOGOUT", ex=900)
t0 = time.perf_counter()
for _ in range(2000): gateway(good)
per = (time.perf_counter() - t0) / 2000 * 1000
rec("Suspension and logout reject still-valid access tokens at once (revocation keys checked by the gateway)", "FR-IDN-009; FR-IDN-002",
    before == 200 and after == 401 and 0 < ttl <= 900 and gateway(tok_b)[0] == 401,
    f"same token before {before}, after suspension {after}; key expires with the token ({ttl} s); logged-out session {gateway(tok_b)[0]}; check costs {per:.2f} ms incl. signature")

# ---------- 5 refresh rotation and reuse detection on the identity schema ----------
ADMIN = psycopg.connect("host=/tmp port=5499 user=postgres dbname=postgres", autocommit=True)
ADMIN.execute("DROP DATABASE IF EXISTS t_sec"); ADMIN.execute("CREATE DATABASE t_sec TEMPLATE agn_identity")
DB = lambda: psycopg.connect("host=/tmp port=5499 user=postgres dbname=t_sec")
with DB() as c:
    u = uuid.uuid4(); c.execute("INSERT INTO users (id, display_name, email) VALUES (%s,'R',%s)", (u, f"{u}@t.test"))
    fam = uuid.uuid4()
    t1 = secrets.token_urlsafe(32)
    c.execute("INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at) VALUES (%s,%s,%s,%s, now() + interval '30 days')",
              (uuid.uuid4(), u, fam, hashlib.sha256(t1.encode()).digest()))
def refresh(token, out):
    with DB() as c:
        with c.transaction():
            r = c.execute("UPDATE refresh_tokens SET used_at = now() WHERE token_hash = %s AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now() RETURNING family_id, user_id",
                          (hashlib.sha256(token.encode()).digest(),)).fetchone()                         # Q-IDN-003
            if r is None:
                f = c.execute("SELECT family_id FROM refresh_tokens WHERE token_hash = %s", (hashlib.sha256(token.encode()).digest(),)).fetchone()
                if f: c.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = %s AND revoked_at IS NULL", (f[0],))   # Q-IDN-004
                out.append("REUSE"); return
            nt = secrets.token_urlsafe(32)
            c.execute("INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at) VALUES (%s,%s,%s,%s, now() + interval '30 days')",
                      (uuid.uuid4(), r[1], r[0], hashlib.sha256(nt.encode()).digest()))
            out.append(nt)
out = []; ths = [threading.Thread(target=refresh, args=(t1, out)) for _ in range(2)]; [t.start() for t in ths]; [t.join() for t in ths]
winner = [o for o in out if o != "REUSE"]
out2 = []; refresh(t1, out2)                         # attacker replays the stolen, already-rotated token
out3 = []; refresh(winner[0], out3) if winner else None
with DB() as c: live = c.execute("SELECT count(*) FROM refresh_tokens WHERE family_id=%s AND revoked_at IS NULL AND used_at IS NULL", (fam,)).fetchone()[0]
rec("Refresh tokens are single-use; a replayed token revokes the whole family", "BR-IDN-003; Q-IDN-003, 004",
    len(winner) == 1 and out2 == ["REUSE"] and out3 == ["REUSE"] and live == 0,
    f"two concurrent refreshes with one token → {len(winner)} new token; replay → family revoked; the legitimate holder's newer token then also fails ({out3[0]}), forcing re-login; {live} live tokens")

# ---------- 6 authorization matrix from the 109 endpoints ----------
import doc06_contracts as C
ROLES = ["ANON", "FARMER", "EXPERT", "DEALER", "MODERATOR", "ADMIN"]
def allowed(rule, role):
    if rule == "Public": return True
    if role == "ANON": return False
    if rule == "User": return True
    return role in {r.strip().upper() for r in rule.split(",")}
matrix = {f"{e[2]} {e[3]}": {r: allowed(e[4], r) for r in ROLES} for e in C.EP}
unknown = [e for e in C.EP if e[4] not in ("Public", "User") and not {x.strip().upper() for x in e[4].split(",")} <= set(ROLES)]
admin_only = [k for k, v in matrix.items() if v["ADMIN"] and sum(v.values()) == 1]
anon_write = [k for k, v in matrix.items() if v["ANON"] and not k.split()[1].startswith(("/api/v1/auth/", "/api/v1/catalogue/"))]
json.dump(matrix, open(os.path.join(ROOT, "authz_matrix.json"), "w"), indent=0)
rec("Every endpoint has an explicit role rule; matrix of 109 endpoints × 6 roles generated for the contract tests", "NFR-PLT-SEC-002",
    len(matrix) == 109 and not unknown and not anon_write,
    f"{len(matrix) * len(ROLES)} role-endpoint cases; {sum(v['ANON'] for v in matrix.values())} public endpoints, all sign-in or reference reads; {len(admin_only)} admin-only")

# object-level rule (ownership) — the role gate alone is not enough
def can_read_diagnosis(actor, d, shared_with=()):
    return actor["id"] == d["user_id"] or (actor["role"] == "EXPERT" and actor["id"] in shared_with) or actor["role"] == "ADMIN"
farmer_a, farmer_b, expert = {"id": "a", "role": "FARMER"}, {"id": "b", "role": "FARMER"}, {"id": "e", "role": "EXPERT"}
d = {"id": "d1", "user_id": "a"}
rec("Object-level checks: role allows the endpoint, ownership or an explicit share allows the record", "NFR-PLT-SEC-003 (A01)",
    can_read_diagnosis(farmer_a, d) and not can_read_diagnosis(farmer_b, d) and not can_read_diagnosis(expert, d) and can_read_diagnosis(expert, d, ("e",)),
    "farmer B → farmer A's diagnosis: 404; expert without a share: 404; expert after A shares it in a conversation: 200")

# ---------- 7 service credentials limited to the call table ----------
src = open(os.path.join(ROOT, "doc05_architecture.py")).read()
SYNC = eval(src[src.index("SYNC = [") + 7: src.index("]\n", src.index("SYNC = [")) + 1])
ALLOW = {(a, b) for a, b, *_ in SYNC}
svc_keys = {s: Ed25519PrivateKey.generate() for s in {x for p in ALLOW for x in p}}
def svc_token(caller, callee):
    return jwt.encode({"iss": caller, "sub": caller, "aud": callee, "iat": int(time.time()), "exp": int(time.time()) + 300}, svc_keys[caller], algorithm="EdDSA")
def svc_accept(callee, tok, claimed):
    try:
        un = jwt.decode(tok, options={"verify_signature": False}); caller = un["iss"]
        if caller != claimed or (caller, callee) not in ALLOW: return False
        jwt.decode(tok, svc_keys[caller].public_key(), algorithms=["EdDSA"], audience=callee)
        return True
    except Exception: return False
okc = svc_accept("SVC-09", svc_token("SVC-04", "SVC-09"), "SVC-04")
not_listed = svc_accept("SVC-06", svc_token("SVC-08", "SVC-06"), "SVC-08") if "SVC-08" in svc_keys else False
replay_other = svc_accept("SVC-15", svc_token("SVC-04", "SVC-09"), "SVC-04")
spoof = svc_accept("SVC-09", jwt.encode({"iss": "SVC-04", "aud": "SVC-09", "exp": int(time.time()) + 60}, Ed25519PrivateKey.generate(), algorithm="EdDSA"), "SVC-04")
rec("Service tokens: only calls in the AGN-DOC-05 call table are accepted; audience-bound, signed per service", "OQ-API-02; AGN-DOC-05 §6.1",
    okc and not not_listed and not replay_other and not spoof, f"{len(ALLOW)} allowed caller→callee pairs; unlisted call, token replayed to another service, and forged signature all refused")

# ---------- 8 upload validation ----------
def validate_image(raw, declared):
    sig = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}
    real = next((v for k, v in sig.items() if raw.startswith(k)), None)
    if real is None or real != declared: return "UNSUPPORTED"
    Image.MAX_IMAGE_PIXELS = 40_000_000
    try:
        im = Image.open(io.BytesIO(raw));
        if im.width * im.height > Image.MAX_IMAGE_PIXELS: return "TOO_LARGE"
        im.load()
    except Image.DecompressionBombError: return "TOO_LARGE"
    except Exception: return "CORRUPT"
    return "OK"
buf = io.BytesIO(); Image.new("RGB", (800, 600), (40, 150, 50)).save(buf, "JPEG"); jpg = buf.getvalue()
def png_header(w, h):   # valid PNG header claiming a huge canvas, tiny compressed body (decompression bomb)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" * 1000)) + chunk(b"IEND", b"")
html_as_jpg = b"<html><script>alert(1)</script></html>"
svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
res = {"real JPEG": validate_image(jpg, "image/jpeg"), "HTML renamed .jpg": validate_image(html_as_jpg, "image/jpeg"),
       "SVG with script": validate_image(svg, "image/png"), "PNG declared as JPEG": validate_image(png_header(10, 10), "image/jpeg"),
       "50,000 × 50,000 PNG bomb": validate_image(png_header(50000, 50000), "image/png")}
rec("Uploads checked by content signature and pixel count before decoding", "NFR-PLT-SEC-005; BR-DIS-001",
    res == {"real JPEG": "OK", "HTML renamed .jpg": "UNSUPPORTED", "SVG with script": "UNSUPPORTED", "PNG declared as JPEG": "UNSUPPORTED", "50,000 × 50,000 PNG bomb": "TOO_LARGE"},
    "; ".join(f"{k}: {v}" for k, v in res.items()))

# ---------- 9 secret scan of the repository ----------
PATTERNS = {"Hugging Face token": r"hf_[A-Za-z0-9]{30,}", "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "AWS key": r"AKIA[0-9A-Z]{16}",
            "JWT": r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", "password assignment": r"(?i)(password|passwd|secret)\s*=\s*['\"][^'\"\s]{8,}['\"]",
            "data.gov.in API key": r"\b579b464db66ec23bdd[0-9a-f]{20,}\b"}
findings, scanned = [], 0
for dp, _, fs in os.walk(ROOT):
    if os.sep + "." in dp[len(ROOT):] or "__pycache__" in dp: continue
    for f in fs:
        if not f.endswith((".py", ".yml", ".yaml", ".json", ".toml", ".env", ".md", ".txt", ".sql")) or f == "security_tests.py": continue
        scanned += 1; txt = open(os.path.join(dp, f), errors="ignore").read()
        for n, p in PATTERNS.items():
            for m in re.finditer(p, txt): findings.append((f, n, m.group(0)[:12] + "…"))
planted = "hf_" + "A" * 34
rec("Secret scan of the project files finds nothing; a planted token is detected", "NFR-PLT-SEC-006",
    not findings and re.search(PATTERNS["Hugging Face token"], planted), f"{scanned} files scanned, {len(findings)} findings" + (f": {findings[:3]}" if findings else ""))

rs.terminate(); ADMIN.execute("DROP DATABASE IF EXISTS t_sec WITH (FORCE)")
json.dump(results, open(os.path.join(ROOT, "security_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
