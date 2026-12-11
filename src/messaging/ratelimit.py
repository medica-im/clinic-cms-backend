"""How often a key may act: a count per fixed window, in Redis."""
import redis.asyncio as aioredis

from messaging.config import config

PREFIX = "messaging:rate:"


def _client() -> aioredis.Redis:
    return aioredis.Redis(
        host=config("REDIS_HOST", default="redis_development"),
        port=config("REDIS_PORT", cast=int, default=6379),
        db=config("REDIS_DATABASE_ID", cast=int, default=0),
    )


async def allow(key: str, *, limit: int, window_seconds: int) -> bool:
    """Counts this attempt; True while the window holds at most `limit` of them."""
    async with _client() as redis:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(PREFIX + key)
            pipe.expire(PREFIX + key, window_seconds, nx=True)
            count, _ = await pipe.execute()
    return count <= limit
