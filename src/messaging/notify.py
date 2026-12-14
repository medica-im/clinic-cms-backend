"""The email that tells a reader a message arrived (tests/messaging/test_notify.py)."""
import re
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from messaging import bridges, inboxes, labels, ratelimit, store

PARIS = ZoneInfo("Europe/Paris")

# A reader who gets bare notices gets at most one per inbox in this time.
THROTTLE_SECONDS = 600
_LINK = re.compile(r"\bhttp(s?)://([^\s/?#]+)", re.IGNORECASE)
_TRAILING = ".,;:!?)]"


@dataclass(frozen=True)
class MailContext:
    """Whose mail account sends, and how the site is named and reached."""
    organization_id: int | None
    site_url: str
    site_name: str


@dataclass(frozen=True)
class Email:
    subject: str
    text: str


def defang(text: str) -> str:
    """http(s) links rewritten so that no mail client makes them clickable."""

    def rewrite(match: re.Match) -> str:
        host, trailing = match.group(2), ""
        while host and host[-1] in _TRAILING:
            host, trailing = host[:-1], host[-1] + trailing
        return f"hxxp{match.group(1)}://{host.replace('.', '[.]')}{trailing}"

    return _LINK.sub(rewrite, text)


def compose(message: store.Message, reader: inboxes.Reader, site: MailContext) -> Email:
    origin = labels.origin_label(message.origin_kind, message.origin)
    author = labels.author_label(user_uid=message.sender_user_uid, role=message.sender_role, name=message.sender_name)
    contact = " / ".join(c for c in (message.sender_email, message.sender_phone) if c)
    sent = message.created_at.astimezone(PARIS).strftime("%d/%m/%Y à %H:%M")
    lines = [
        f"Vous avez reçu un message sur {site.site_name}.",
        f"Origine : {origin}",
        f"De : {author} — {contact}",
        f"Le {sent}",
        "",
    ]
    if reader.with_body:
        if message.links:
            lines += ["Ce message contient des liens : ne les ouvrez qu'avec la plus grande prudence.", ""]
        lines += [defang(message.body), ""]
    lines.append(f"Lisez-le et répondez depuis votre messagerie : {site.site_url}/web/messages")
    return Email(subject=f"Nouveau message · {origin}", text="\n".join(lines))


async def notify(message_uid: uuid.UUID) -> None:
    """Emails each reader of the message's inbox who has an address."""
    message = await store.get(message_uid)
    if message is None or message.quarantine_reason:
        return
    site = await bridges.org_mail_context(message.org_uid)
    for reader in await inboxes.readers(message.inbox_uid):
        if not reader.email or not reader.notify:
            continue
        if not reader.with_body and not await ratelimit.allow(
            f"notify:{message.inbox_uid}:{reader.uid}", limit=1, window_seconds=THROTTLE_SECONDS
        ):
            continue
        email = compose(message, reader, site)
        bridges.send_email(reader.email, email.subject, email.text, site.organization_id)
        await store.mark_delivered(message_uid)
