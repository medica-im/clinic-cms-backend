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

from django.conf import settings
from pydantic import BaseModel

from messaging import bridges, inboxes, live, ratelimit, store
from messaging.contact import Problem, check_contact
from messaging.store import NewMessage, StoredLink
from messaging.text import clean_body, clean_name, links_in

MAX_BODY = 5000
MAX_NAME = 100
MAX_LINKS = 5
# A person takes longer than this to write anything; a robot posts at once.
MIN_FILL_MS = 3000
HOUR = 3600
LIMITS = {"ip": 5, "sender": 5, "inbox": 30}

_RANK = {"staff": 1, "administrator": 2, "superuser": 3}
_NEEDED = {"public": 0, "staff": 1, "administrator": 2}


class Submission(BaseModel):
    inbox_uid: str
    # Only read from someone signed out; a signed-in sender is named by their account.
    name: str | None = None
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
    key = hmac.new(settings.SECRET_KEY.encode(), f"messaging-ip:{month}".encode(), hashlib.sha256).digest()
    return hmac.new(key, ip.encode(), hashlib.sha256).hexdigest()


async def _stored_links(body: str) -> list[StoredLink]:
    found = links_in(body)
    bad = await store.flagged([link.url for link in found]) if found else set()
    return [StoredLink(**vars(link), flagged=link.url in bad) for link in found]


async def _quarantine_reason(links: list[StoredLink], email: str | None) -> str | None:
    if any(link.flagged for link in links):
        return "flagged_link"
    if email and await store.is_disposable(email.rsplit("@", 1)[1]):
        return "disposable_email"
    if len(links) > MAX_LINKS:
        return "many_links"
    return None


def _name_problem(name: str) -> Problem | None:
    if not name:
        return Problem("name", "missing")
    return Problem("name", "too_long") if len(name) > MAX_NAME else None


async def receive(
    submission: Submission,
    *,
    ip: str,
    user_uid: str | None,
    role: str | None,
    org: str,
    user_name: str | None = None,
    site: str = "",
) -> uuid.UUID | None:
    """The stored message's uid, or None when it was dropped. Refused: the sender can act on it.

    `org` is the organization of the site the message is written through: it is written to that
    organization's inboxes, between its members, and belongs to it."""
    inbox = await inboxes.inbox(submission.inbox_uid)
    if inbox is None or not inbox.enabled:
        raise Refused(404, "inbox_closed")
    # Every inbox belongs to one organization, a member's own included: they have one in each.
    if inbox.org_uid != org:
        raise Refused(404, "inbox_closed")
    if inbox.kind == "user" and not all([await inboxes.is_member(owner.uid, org) for owner in await inboxes.readers(inbox.uid)]):
        raise Refused(404, "inbox_closed")
    if inbox.kind != "site":
        offered = await inboxes.site_settings(org)
        if not (offered.entry_forms if inbox.kind == "entry" else offered.user_inbox):
            raise Refused(404, "inbox_closed")
    if not may_write(inbox.audience, role) or (inbox.kind == "user" and user_uid is None):
        raise Refused(403, "audience")
    if inbox.kind == "user":
        if not await inboxes.is_member(user_uid, org):
            raise Refused(403, "audience")
        mine = await inboxes.find_user_inbox(user_uid, org_uid=org)
        if mine is not None and not mine.enabled:
            raise Refused(409, "direct_messages_off")
    if submission.website or (user_uid is None and submission.elapsed_ms < MIN_FILL_MS):
        return None

    body = clean_body(submission.body)
    if not body or len(body) > MAX_BODY:
        raise Refused(422, "body")
    name = user_name if user_uid else clean_name(submission.name or "")
    problems = [_name_problem(name)] if user_uid is None else []
    contact = await asyncio.to_thread(
        check_contact,
        submission.email,
        submission.phone,
        email_confirmed=submission.email_confirmed,
        required=user_uid is None,
    )
    problems += contact if isinstance(contact, list) else []
    problems = [p for p in problems if p]
    if problems:
        raise Refused(422, "contact", problems)

    # A signed-in sender is known and limited by account: the proof of work is for visitors.
    if user_uid is None and not await asyncio.to_thread(bridges.altcha_verify, submission.altcha):
        raise Refused(400, "altcha")
    hashed = ip_hash(ip)
    for scope, key in (("ip", hashed), ("sender", contact.email or contact.phone or user_uid), ("inbox", inbox.uid)):
        if not await ratelimit.allow(f"{scope}:{key}", limit=LIMITS[scope], window_seconds=HOUR):
            raise Refused(429, "rate_limited")
    if await store.is_blocked(inbox.uid, email=contact.email, ip_hash=hashed):
        return None

    links = await _stored_links(body)
    reason = await _quarantine_reason(links, contact.email)
    uid = await store.add(
        NewMessage(
            inbox_uid=inbox.uid,
            org_uid=org,
            origin_kind=inbox.kind,
            origin={"site": site} | (await inboxes.entry_origin(inbox.uid) if inbox.kind == "entry" else {}),
            sender_user_uid=user_uid,
            sender_role=role if user_uid else None,
            sender_name=name or None,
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
    # Quarantined too: the unwanted tab shows it.
    await live.publish(inbox.uid, "new")
    return uid


async def reply(
    message_uid: uuid.UUID,
    body: str,
    *,
    reader_uid: str,
    reader_role: str | None,
    reader_name: str | None,
    site: str,
) -> uuid.UUID:
    """Answers a signed-in sender in their own inbox, from the reader who answers.

    It needs no opt-in, since it answers a message they wrote, and it opens nothing: the
    inbox stays as the user left it. A visitor has no inbox: answer by email or phone.
    Refused when either side opted out of internal messages, or the sender left."""
    original = await store.get(message_uid)
    if original is None:
        raise LookupError(message_uid)
    if original.sender_user_uid is None:
        raise Refused(409, "no_account")
    body = clean_body(body)
    if not body or len(body) > MAX_BODY:
        raise Refused(422, "body")
    mine = await inboxes.find_user_inbox(reader_uid, org_uid=original.org_uid)
    if mine is not None and not mine.enabled:
        raise Refused(409, "direct_messages_off")
    try:
        theirs = await inboxes.user_inbox(original.sender_user_uid, org_uid=original.org_uid)
    except LookupError:
        raise Refused(409, "no_account")
    if not theirs.enabled:
        raise Refused(409, "direct_messages_off")
    uid = await store.add(
        NewMessage(
            inbox_uid=theirs.uid,
            org_uid=original.org_uid,
            origin_kind="user",
            origin={"site": site},
            sender_user_uid=reader_uid,
            sender_role=reader_role,
            sender_name=reader_name,
            sender_email=None,
            sender_phone=None,
            body=body,
            links=await _stored_links(body),
            quarantine_reason=None,
            ip_hash=None,
        )
    )
    await store.set_status(message_uid, "answered")
    await asyncio.to_thread(bridges.enqueue_notification, uid)
    await live.publish(theirs.uid, "new")
    await live.publish(original.inbox_uid, "changed")
    return uid
