"""What a submitted message goes through before an inbox holds it.

The sender is told what they can correct: a closed inbox, an audience, the
body, the contact, the proof of work, too many messages. What would teach a
robot how to pass is never told: a honeypot, a form filled too fast or a
blocked sender are dropped, and a suspicious message is quarantined, each
answered as a delivered one.
"""
import asyncio
import hashlib
import hmac
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel

from messaging import bridges, inboxes, ratelimit, store
from messaging.config import config
from messaging.contact import Problem, check_contact
from messaging.store import NewMessage, StoredLink
from messaging.text import clean_body, links_in

MAX_BODY = 5000
MAX_LINKS = 5
# A person takes longer than this to write anything; a robot posts at once.
MIN_FILL_MS = 3000
HOUR = 3600
LIMITS = {"ip": 5, "sender": 5, "inbox": 30}

_RANK = {"staff": 1, "administrator": 2, "superuser": 3}
_NEEDED = {"public": 0, "staff": 1, "administrator": 2}


class Submission(BaseModel):
    inbox_uid: str
    email: str | None = None
    phone: str | None = None
    body: str
    # The sender kept an address after being offered a correction.
    email_confirmed: bool = False
    altcha: str = ""
    # The honeypot: hidden from people, filled by robots.
    website: str = ""
    elapsed_ms: int = 0


class Refused(Exception):
    def __init__(self, status: int, code: str, problems: list[Problem] | None = None):
        super().__init__(code)
        self.status, self.code, self.problems = status, code, problems


def may_write(audience: str, role: str | None) -> bool:
    """Whether someone of this role on the site may write to an inbox open to `audience`."""
    return _RANK.get(role or "", 0) >= _NEEDED[audience]


def ip_hash(ip: str, when: datetime | None = None) -> str:
    """The sender's address under a key that changes every month: comparable within
    the month, for limits and blocks, and never stored as such."""
    month = (when or datetime.now(timezone.utc)).strftime("%Y-%m")
    key = hmac.new(config("SECRET_KEY").encode(), f"messaging-ip:{month}".encode(), hashlib.sha256).digest()
    return hmac.new(key, ip.encode(), hashlib.sha256).hexdigest()


async def _quarantine_reason(links: list[StoredLink], email: str | None) -> str | None:
    if any(link.flagged for link in links):
        return "flagged_link"
    if email and await store.is_disposable(email.rsplit("@", 1)[1]):
        return "disposable_email"
    if len(links) > MAX_LINKS:
        return "many_links"
    return None


async def receive(submission: Submission, *, ip: str, user_uid: str | None, role: str | None) -> uuid.UUID | None:
    """The stored message's uid, or None when it was dropped. Refused: the sender can act on it."""
    inbox = await inboxes.inbox(submission.inbox_uid)
    if inbox is None or not inbox.enabled:
        raise Refused(404, "inbox_closed")
    if not may_write(inbox.audience, role):
        raise Refused(403, "audience")
    if submission.website or submission.elapsed_ms < MIN_FILL_MS:
        return None

    body = clean_body(submission.body)
    if not body or len(body) > MAX_BODY:
        raise Refused(422, "body")
    contact = await asyncio.to_thread(
        check_contact, submission.email, submission.phone, email_confirmed=submission.email_confirmed
    )
    if isinstance(contact, list):
        raise Refused(422, "contact", contact)

    if not await asyncio.to_thread(bridges.altcha_verify, submission.altcha):
        raise Refused(400, "altcha")
    hashed = ip_hash(ip)
    for scope, key in (("ip", hashed), ("sender", contact.email or contact.phone), ("inbox", inbox.uid)):
        if not await ratelimit.allow(f"{scope}:{key}", limit=LIMITS[scope], window_seconds=HOUR):
            raise Refused(429, "rate_limited")
    if await store.is_blocked(inbox.uid, email=contact.email, ip_hash=hashed):
        return None

    found = links_in(body)
    bad = await store.flagged([link.url for link in found]) if found else set()
    links = [StoredLink(**vars(link), flagged=link.url in bad) for link in found]
    reason = await _quarantine_reason(links, contact.email)
    uid = await store.add(
        NewMessage(
            inbox_uid=inbox.uid,
            org_uid=inbox.org_uid,
            sender_user_uid=user_uid,
            sender_email=contact.email,
            sender_phone=contact.phone,
            body=body,
            links=links,
            quarantine_reason=reason,
            ip_hash=hashed,
        )
    )
    if reason is None:
        await asyncio.to_thread(bridges.enqueue_notification, uid)
    return uid
