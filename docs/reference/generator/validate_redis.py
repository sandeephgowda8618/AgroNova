"""Exercises the AGN-DOC-11 Redis patterns against a real redis-server. Writes redis_results.json."""
import json, subprocess, time, uuid, threading, random, redis

subprocess.run(["redis-server", "--port", "6399", "--daemonize", "yes", "--save", "", "--appendonly", "no",
                "--maxmemory", "64mb", "--maxmemory-policy", "volatile-lru"], check=True)
time.sleep(0.5)
r0 = redis.Redis(port=6399, db=0); r1 = redis.Redis(port=6399, db=1)
r0.flushall()
res = []

def check(name, ref, cond, detail):
    res.append(dict(test=name, ref=ref, ok=bool(cond), detail=detail)); print(("PASS " if cond else "FAIL ") + name, detail)

# 1 fixed-window rate limit: 30 per hour (BR-AST-006)
def allow(user, limit=30, window=3600):
    k = f"agn:assistant:rate:{user}:h:{time.strftime('%Y%m%d%H')}"
    p = r1.pipeline(); p.incr(k); p.expire(k, window, nx=True); n, _ = p.execute()
    return n <= limit, k
ok = [allow("u1")[0] for _ in range(31)]
k = allow("u1")[1]
check("Rate limit allows 30, rejects the 31st", "BR-AST-006", ok[:30] == [True]*30 and ok[30] is False, f"ttl={r1.ttl(k)} s")

# 2 leader lock: exclusive acquire, renew, safe release (ADR-013)
REL = r1.register_script("if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end")
REN = r1.register_script("if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end")
lk = "agn:market:lock:scheduler"; a, b = str(uuid.uuid4()), str(uuid.uuid4())
got_a = r1.set(lk, a, nx=True, px=30000); got_b = r1.set(lk, b, nx=True, px=30000)
ren_b = REN(keys=[lk], args=[b, 30000]); rel_b = REL(keys=[lk], args=[b]); still = r1.get(lk) == a.encode()
rel_a = REL(keys=[lk], args=[a])
check("Leader lock is exclusive; a non-owner can neither renew nor release it", "ADR-013",
      got_a and not got_b and ren_b == 0 and rel_b == 0 and still and rel_a == 1, "owner A held, B refused")

# 3 concurrent contenders: exactly one wins
wins = []
def contend(i):
    if r1.set("agn:forecasting:lock:scheduler", f"t{i}", nx=True, px=30000): wins.append(i)
ts = [threading.Thread(target=contend, args=(i,)) for i in range(20)]; [t.start() for t in ts]; [t.join() for t in ts]
check("20 concurrent contenders: exactly one acquires", "ADR-013", len(wins) == 1, f"winner={wins}")

# 4 idempotency store: first request stores, replay returns stored, different body detected
def idem(user, key, body, resp):
    k = f"agn:dealer:idem:{user}:{key}"; h = str(hash(body))
    if r1.hsetnx(k, "req", h):
        r1.hset(k, "resp", resp); r1.expire(k, 86400); return "stored", resp
    stored = r1.hgetall(k)
    return ("replay", stored[b"resp"].decode()) if stored[b"req"].decode() == h else ("mismatch", None)
s1 = idem("u1", "K1", "body", "201 review r1"); s2 = idem("u1", "K1", "body", "201 review r2"); s3 = idem("u1", "K1", "other", "x")
check("Idempotency-Key: replay returns first response; different body is a mismatch", "AGN-DOC-06 §3",
      s1[0] == "stored" and s2 == ("replay", "201 review r1") and s3[0] == "mismatch", f"{s1[0]}, {s2[0]}, {s3[0]}")

# 5 cache-aside with jittered TTL and invalidation
def ttl_jitter(base): return int(base * random.uniform(0.9, 1.1))
ttls = []
for i in range(50):
    kk = f"agn:profile:profile:u{i}"; r0.set(kk, "{}", ex=ttl_jitter(600)); ttls.append(r0.ttl(kk))
r0.delete("agn:profile:profile:u3")
check("Cache-aside TTLs are jittered within ±10% and delete invalidates", "AGN-DOC-11 §3",
      min(ttls) >= 539 and max(ttls) <= 660 and len(set(ttls)) > 10 and r0.get("agn:profile:profile:u3") is None, f"ttl range {min(ttls)}–{max(ttls)} s")

# 6 single-flight: one loader among concurrent misses
loads = []
def get_with_sf(key):
    v = r0.get(key)
    if v: return v
    if r0.set(f"agn:profile:sf:{key}", "1", nx=True, ex=5):
        time.sleep(0.05); loads.append(1); r0.set(key, "value", ex=600)
        return b"value"
    for _ in range(50):
        time.sleep(0.01); v = r0.get(key)
        if v: return v
ts = [threading.Thread(target=get_with_sf, args=("agn:profile:profile:hot",)) for _ in range(25)]; [t.start() for t in ts]; [t.join() for t in ts]
check("Single-flight: 25 concurrent misses cause one load", "AGN-DOC-11 §3", len(loads) == 1, f"loads={len(loads)}")

# 7 presence expires without heartbeat
r0.set("agn:messaging:presence:u9", "hub-a", ex=1); time.sleep(1.3)
check("Presence key expires when heartbeats stop", "FR-MSG-004", r0.get("agn:messaging:presence:u9") is None, "1 s TTL in test (60 s in design)")

# 8 pub/sub fan-out to two hub replicas
got = {"A": [], "B": []}
def sub(name):
    ps = redis.Redis(port=6399).pubsub(); ps.subscribe("agn:messaging:conv:c1")
    t0 = time.time()
    while time.time() - t0 < 2:
        m = ps.get_message(timeout=0.1)
        if m and m["type"] == "message": got[name].append(m["data"]); break
ts = [threading.Thread(target=sub, args=(n,)) for n in "AB"]; [t.start() for t in ts]; time.sleep(0.3)
t0 = time.perf_counter(); n = r0.publish("agn:messaging:conv:c1", "seq 42"); [t.join() for t in ts]; dt = (time.perf_counter() - t0) * 1000
check("Pub/sub delivers a frame to both hub replicas", "ADR-009", n == 2 and got["A"] and got["B"], f"{n} subscribers")

# 9 eviction policy keeps keys without TTL and evicts TTL keys
cfg = r0.config_get("maxmemory-policy")["maxmemory-policy"]
check("Eviction policy is volatile-lru", "AGN-DOC-11 §2", cfg == "volatile-lru", cfg)

subprocess.run(["redis-cli", "-p", "6399", "shutdown", "nosave"])
json.dump(res, open("redis_results.json", "w"), indent=1)
print(sum(x["ok"] for x in res), "of", len(res), "pass")
