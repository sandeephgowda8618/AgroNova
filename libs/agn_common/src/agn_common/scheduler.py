"""Leader lock for scheduled jobs (ADR-013): agn:<service>:lock:<job>, 30 s TTL renewed every 10 s,
released by compare-and-delete so a replica never deletes another replica's lock."""
import secrets

_RELEASE = """if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"""
_RENEW = """if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"""


class LeaderLock:
    def __init__(self, redis, service: str, job: str, ttl_ms: int = 30_000) -> None:
        self.redis, self.key, self.ttl_ms = redis, f"agn:{service}:lock:{job}", ttl_ms
        self.token = secrets.token_hex(16)

    async def acquire(self) -> bool:
        return bool(await self.redis.set(self.key, self.token, nx=True, px=self.ttl_ms))

    async def renew(self) -> bool:
        return bool(await self.redis.eval(_RENEW, 1, self.key, self.token, self.ttl_ms))

    async def release(self) -> bool:
        return bool(await self.redis.eval(_RELEASE, 1, self.key, self.token))
