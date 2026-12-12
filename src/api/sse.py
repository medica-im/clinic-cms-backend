"""The loop every live stream shares: Redis messages in, Server-Sent Events out.

No FastAPI in here, so a worker can import what lives beside it. A stream ends as soon
as the client leaves or the server is stopping: an endless one would hold the process
(api/stopping.py) and hang a restart.
"""
import inspect
import json

# How often a stream checks that its client is still there and the server is
# not stopping, and how often it sends a comment so proxies (60 s read
# timeout) keep an idle stream open.
CHECK_EVERY = 1
HEARTBEAT = 20
RETRY_MS = 5000


def frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def relay(pubsub, pick, event: str, is_disconnected, stopping):
    """The SSE frames of one stream.

    `pick(raw)`, sync or async, returns the data to send for a Redis message, or None to
    leave it out. EventSource reconnects by itself after the stream ends."""
    yield f"retry: {RETRY_MS}\n\n"
    quiet = 0
    while not stopping.is_set() and not await is_disconnected():
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=CHECK_EVERY)
        if message is None:
            quiet += CHECK_EVERY
            if quiet >= HEARTBEAT:
                quiet = 0
                yield ": ping\n\n"
            continue
        data = pick(message.get("data"))
        if inspect.isawaitable(data):
            data = await data
        if data is not None:
            yield frame(event, data)
