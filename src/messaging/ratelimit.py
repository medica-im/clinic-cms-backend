"""How often a key may act: a count per fixed window, in Redis."""
import redis.asyncio as aioredis
from django.conf import settings

PREFIX = "messaging:rate:"


def _client() -> aioredis.Redis:
    return aioredis.Redis(
        host=settings.REDIS_HOST, port=int(settings.REDIS_PORT), db=int(settings.REDIS_DATABASE_ID)
    )


async def allow(key: str, *, limit: int, window_seconds: int) -> bool:
    """Counts this attempt; True while the window holds at most `limit` of them."""
    async with _client() as redis:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(PREFIX + key)
            pipe.expire(PREFIX + key, window_seconds, nx=True)
            count, _ = await pipe.execute()
    return count <= limit
