"""ALTCHA proof of work: issue a signed challenge, accept a solved one once.

No FastAPI in here, so a form's own endpoint can call `verify` in-process.
"""
import time

from altcha import Payload, create_challenge, verify_solution
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured

ALGORITHM = "PBKDF2/SHA-256"

# A solved payload may reach us a little after its challenge expired, and a
# remembered signature must outlive the challenge it came from.
CLOCK_MARGIN_SECONDS = 60


def _secret() -> str:
    secret = settings.ALTCHA_HMAC_SECRET
    if not secret:
        raise ImproperlyConfigured("ALTCHA_HMAC_SECRET is not set")
    return secret


def new_challenge() -> dict:
    """A signed challenge, in the shape the widget fetches."""
    challenge = create_challenge(
        ALGORITHM,
        settings.ALTCHA_COST,
        expires_at=int(time.time()) + settings.ALTCHA_TTL_SECONDS,
        hmac_secret=_secret(),
    )
    return challenge.to_dict()


def verify(payload: object) -> bool:
    """True the first time a correctly solved, unexpired payload of ours is presented."""
    secret = _secret()
    if not isinstance(payload, str) or not payload:
        return False
    if not verify_solution(payload, secret).verified:
        return False
    signature = Payload.from_base64(payload).challenge.signature
    remembered_for = max(settings.ALTCHA_TTL_SECONDS, 0) + CLOCK_MARGIN_SECONDS
    return cache.add(f"altcha:used:{signature}", 1, timeout=remembered_for)
