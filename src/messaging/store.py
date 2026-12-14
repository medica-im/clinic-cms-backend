"""Messages, blocked senders and the lists that flag links and addresses."""
import uuid
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.db import transaction
from django.db.models import BooleanField, Count, ExpressionWrapper, F, Func, IntegerField, Q
from django.utils import timezone
from pydantic import BaseModel

from messaging import models

Status = Literal["new", "read", "answered", "archived"]

BATCH = 10_000
DAYS_PER_MONTH = 30.4375


class StoredLink(BaseModel):
    url: str
    host: str
    host_ascii: str
    # On a phishing or malware list when the message arrived.
    flagged: bool


class NewMessage(BaseModel):
    inbox_uid: str
    org_uid: str
    origin_kind: Literal["site", "entry", "user"]
    origin: dict[str, str]
    sender_user_uid: str | None
    sender_role: str | None
    sender_name: str | None
    sender_email: str | None
    sender_phone: str | None
    body: str
    links: list[StoredLink]
    quarantine_reason: str | None
    ip_hash: str | None


class Message(BaseModel):
    uid: uuid.UUID
    inbox_uid: str
    org_uid: str
    origin_kind: Literal["site", "entry", "user"]
    origin: dict[str, str]
    sender_user_uid: str | None
    sender_role: str | None
    sender_name: str | None
    sender_email: str | None
    sender_phone: str | None
    body: str
    links: list[StoredLink]
    status: Status
    quarantine_reason: str | None
    created_at: datetime
    delivered_at: datetime | None = None
    read_at: datetime | None = None


class Seen(BaseModel):
    user_uid: str
    seen_at: datetime


def _live():
    return models.Message.objects.filter(deleted_at__isnull=True)


async def add(message: NewMessage) -> uuid.UUID:
    row = await models.Message.objects.acreate(
        **message.model_dump(exclude={"links"}), links=[link.model_dump() for link in message.links]
    )
    return row.uid


async def get(uid: uuid.UUID) -> Message | None:
    row = await _live().filter(uid=uid).afirst()
    return Message.model_validate(row, from_attributes=True) if row else None


async def listing(
    inbox_uids: list[str], *, org_uid: str, quarantined: bool = False, limit: int = 200
) -> list[Message]:
    """The inboxes' messages written through this organization, newest first; the quarantined ones
    only when asked for. A member's own inbox serves all their organizations."""
    rows = _live().filter(
        inbox_uid__in=inbox_uids, org_uid=org_uid, quarantine_reason__isnull=not quarantined
    )
    found = [Message.model_validate(row, from_attributes=True) async for row in rows.order_by("-created_at")[:limit]]
    # Listed to a reader: it has reached the recipient. Stamped once.
    await models.Message.objects.filter(uid__in=[m.uid for m in found], delivered_at__isnull=True).aupdate(
        delivered_at=timezone.now()
    )
    return found


async def mark_delivered(uid: uuid.UUID) -> None:
    """It reached a recipient (a notification email went out): stamped once."""
    await models.Message.objects.filter(uid=uid, delivered_at__isnull=True).aupdate(delivered_at=timezone.now())


async def mark_seen(uid: uuid.UUID, user_uid: str) -> None:
    """A reader opened the message: recorded once per reader; the first sight is the read time."""
    now = timezone.now()
    row = await _live().filter(uid=uid).afirst()
    if row is None:
        return
    await models.MessageSeen.objects.aget_or_create(message=row, user_uid=user_uid)
    await models.Message.objects.filter(uid=uid, read_at__isnull=True).aupdate(read_at=now)
    await models.Message.objects.filter(uid=uid, delivered_at__isnull=True).aupdate(delivered_at=now)
    if row.status == "new":
        await models.Message.objects.filter(uid=uid, status="new").aupdate(status="read")


async def seen_by(uid: uuid.UUID) -> list[Seen]:
    rows = models.MessageSeen.objects.filter(message_id=uid).order_by("seen_at", "id")
    return [Seen(user_uid=r.user_uid, seen_at=r.seen_at) async for r in rows]


async def sent(user_uid: str, *, org_uid: str, limit: int = 200) -> list[Message]:
    """What this user wrote through this organization, newest first, kept even when the recipient
    deleted it, until they delete their own copy."""
    rows = models.Message.objects.filter(sender_user_uid=user_uid, org_uid=org_uid, sender_deleted_at__isnull=True)
    return [Message.model_validate(row, from_attributes=True) async for row in rows.order_by("-created_at")[:limit]]


async def delete_sent(uid: uuid.UUID, user_uid: str) -> bool:
    """Deletes the sender's own copy only. False: not theirs."""
    changed = await models.Message.objects.filter(
        uid=uid, sender_user_uid=user_uid, sender_deleted_at__isnull=True
    ).aupdate(sender_deleted_at=timezone.now())
    return changed > 0


class Metadata(BaseModel):
    """What can be said of a message without saying what it holds: when, where from,
    in what state, and whether its sender was signed in. No body, name, address,
    number or link."""
    uid: uuid.UUID
    inbox_uid: str
    origin_kind: Literal["site", "entry", "user"]
    origin: dict[str, str]
    status: Status
    quarantine_reason: str | None
    signed_in: bool
    sender_role: str | None
    link_count: int
    created_at: datetime


_METADATA_COLUMNS = ("uid", "inbox_uid", "origin_kind", "origin", "status", "quarantine_reason", "sender_role", "created_at")


async def metadata(org_uid: str, *, limit: int = 500) -> list[Metadata]:
    """The organization's messages, newest first, without any of their content."""
    rows = (
        _live()
        .filter(org_uid=org_uid)
        .annotate(
            signed_in=ExpressionWrapper(Q(sender_user_uid__isnull=False), output_field=BooleanField()),
            link_count=Func(F("links"), function="jsonb_array_length", output_field=IntegerField()),
        )
        .order_by("-created_at")
        .values(*_METADATA_COLUMNS, "signed_in", "link_count")[:limit]
    )
    return [Metadata(**row) async for row in rows]


async def set_status(uid: uuid.UUID, status: Status) -> None:
    await _live().filter(uid=uid).aupdate(status=status)


async def delete(uid: uuid.UUID) -> None:
    """Gone at once for every reader; the purge removes the row."""
    await _live().filter(uid=uid).aupdate(deleted_at=timezone.now())


@sync_to_async
def mark_spam(uid: uuid.UUID) -> str | None:
    """Blocks the message's sender, by email and by address hash, for its inbox, and deletes it.
    Returns the inbox uid, or None for an unknown message."""
    with transaction.atomic():
        row = _live().filter(uid=uid).first()
        if row is None:
            return None
        if row.sender_email or row.ip_hash:
            models.BlockedSender.objects.create(inbox_uid=row.inbox_uid, email=row.sender_email, ip_hash=row.ip_hash)
        row.deleted_at = timezone.now()
        row.save(update_fields=["deleted_at"])
        return row.inbox_uid


async def unread_counts(inbox_uids: list[str], *, org_uid: str) -> dict[str, int]:
    rows = (
        _live()
        .filter(inbox_uid__in=inbox_uids, org_uid=org_uid, status="new", quarantine_reason__isnull=True)
        .values("inbox_uid")
        .annotate(n=Count("uid"))
    )
    counts = {row["inbox_uid"]: row["n"] async for row in rows}
    return {uid: counts.get(uid, 0) for uid in inbox_uids}


async def unwanted_counts(inbox_uids: list[str], *, org_uid: str) -> dict[str, int]:
    """The held-back messages of each inbox, written through this organization, that nobody has looked at yet."""
    rows = (
        _live()
        .filter(inbox_uid__in=inbox_uids, org_uid=org_uid, status="new", quarantine_reason__isnull=False)
        .values("inbox_uid")
        .annotate(n=Count("uid"))
    )
    counts = {row["inbox_uid"]: row["n"] async for row in rows}
    return {uid: counts.get(uid, 0) for uid in inbox_uids}


async def organizations() -> list[str]:
    """The organizations that hold messages."""
    rows = models.Message.objects.order_by("org_uid").values_list("org_uid", flat=True).distinct()
    return [org async for org in rows]


async def purge(org_uid: str, *, retention_months: int) -> int:
    """Removes the organization's deleted messages and those older than its retention.

    Direct messages never expire: their user clears them when they choose. Only
    what they deleted is removed."""
    cutoff = timezone.now() - timedelta(days=round(DAYS_PER_MONTH * retention_months))
    # Deleted by the recipient side AND, for a member's message, by its sender too: each keeps their copy.
    gone = Q(deleted_at__isnull=False) & (Q(sender_user_uid__isnull=True) | Q(sender_deleted_at__isnull=False))
    expired = gone | (Q(created_at__lt=cutoff) & ~Q(origin_kind="user"))
    removed, _ = await models.Message.objects.filter(expired, org_uid=org_uid).adelete()
    return removed


async def block_sender(inbox_uid: str, *, email: str | None, ip_hash: str | None) -> None:
    await models.BlockedSender.objects.acreate(inbox_uid=inbox_uid, email=email, ip_hash=ip_hash)


async def is_blocked(inbox_uid: str, *, email: str | None, ip_hash: str | None) -> bool:
    # Built apart: filter(email=None) would match every block made by address hash alone.
    known = Q(pk__in=[])
    if email:
        known |= Q(email=email)
    if ip_hash:
        known |= Q(ip_hash=ip_hash)
    return await models.BlockedSender.objects.filter(known, inbox_uid=inbox_uid).aexists()


@sync_to_async
def replace_disposable_domains(domains: list[str]) -> None:
    fresh = sorted({d.strip().lower() for d in domains if d.strip()})
    with transaction.atomic():
        models.DisposableDomain.objects.all().delete()
        models.DisposableDomain.objects.bulk_create(
            (models.DisposableDomain(domain=d) for d in fresh), batch_size=BATCH, ignore_conflicts=True
        )


async def is_disposable(domain: str) -> bool:
    return await models.DisposableDomain.objects.filter(domain=domain.lower()).aexists()


@sync_to_async
def replace_blocklist(source: str, *, hosts: list[str], urls: list[str]) -> None:
    """The whole list of one source, in place of what it gave before."""
    entries = [
        models.UrlBlocklistEntry(kind="host", value=h, source=source)
        for h in sorted({h.strip().lower() for h in hosts if h.strip()})
    ] + [
        models.UrlBlocklistEntry(kind="url", value=u, source=source) for u in sorted({u.strip() for u in urls if u.strip()})
    ]
    with transaction.atomic():
        models.UrlBlocklistEntry.objects.filter(source=source).delete()
        models.UrlBlocklistEntry.objects.bulk_create(entries, batch_size=BATCH, ignore_conflicts=True)


def _host_and_parents(host: str) -> list[str]:
    labels = host.split(".")
    return [".".join(labels[i:]) for i in range(len(labels) - 1)]


async def flagged(urls: list[str]) -> set[str]:
    """Those of `urls` on a list: the whole URL, or its host or a parent domain of it."""
    candidates = {url: _host_and_parents((urlsplit(url).hostname or "").lower()) for url in urls}
    hosts = sorted({h for hs in candidates.values() for h in hs})
    rows = models.UrlBlocklistEntry.objects.filter(
        Q(kind="host", value__in=hosts) | Q(kind="url", value__in=list(urls))
    ).values_list("kind", "value")
    found = [(kind, value) async for kind, value in rows]
    bad_hosts = {value for kind, value in found if kind == "host"}
    bad_urls = {value for kind, value in found if kind == "url"}
    return {url for url, hs in candidates.items() if url in bad_urls or bad_hosts.intersection(hs)}
