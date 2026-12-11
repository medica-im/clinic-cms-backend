"""Messages, blocked senders and the lists that flag links and addresses, in Postgres."""
import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from messaging.db import connection

Status = Literal["new", "read", "answered", "archived"]


class StoredLink(BaseModel):
    url: str
    host: str
    host_ascii: str
    # On a phishing or malware list when the message arrived.
    flagged: bool


class NewMessage(BaseModel):
    inbox_uid: str
    org_uid: str
    sender_user_uid: str | None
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
    sender_user_uid: str | None
    sender_email: str | None
    sender_phone: str | None
    body: str
    links: list[StoredLink]
    status: Status
    quarantine_reason: str | None
    created_at: datetime


_COLUMNS = """uid, inbox_uid, org_entry_uid AS org_uid, sender_user_uid, sender_email, sender_phone,
              body, links, status, quarantine_reason, created_at"""


async def add(message: NewMessage) -> uuid.UUID:
    uid = uuid.uuid4()
    async with connection() as conn:
        await conn.execute(
            """INSERT INTO messaging_messages
                   (uid, inbox_uid, org_entry_uid, sender_user_uid, sender_email, sender_phone,
                    body, links, quarantine_reason, ip_hash)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                uid, message.inbox_uid, message.org_uid, message.sender_user_uid, message.sender_email,
                message.sender_phone, message.body, Jsonb([link.model_dump() for link in message.links]),
                message.quarantine_reason, message.ip_hash,
            ),
        )
    return uid


async def get(uid: uuid.UUID) -> Message | None:
    async with connection() as conn:
        cur = await conn.execute(
            f"SELECT {_COLUMNS} FROM messaging_messages WHERE uid = %s AND deleted_at IS NULL", (uid,)
        )
        row = await cur.fetchone()
    return Message(**row) if row else None


async def listing(inbox_uids: list[str], *, quarantined: bool = False, limit: int = 200) -> list[Message]:
    """The inboxes' messages, newest first; the quarantined ones only when asked for."""
    async with connection() as conn:
        cur = await conn.execute(
            f"""SELECT {_COLUMNS} FROM messaging_messages
                WHERE inbox_uid = ANY(%s) AND deleted_at IS NULL
                  AND (quarantine_reason IS NOT NULL) = %s
                ORDER BY created_at DESC LIMIT %s""",
            (list(inbox_uids), quarantined, limit),
        )
        return [Message(**row) for row in await cur.fetchall()]


async def set_status(uid: uuid.UUID, status: Status) -> None:
    async with connection() as conn:
        await conn.execute(
            "UPDATE messaging_messages SET status = %s WHERE uid = %s AND deleted_at IS NULL", (status, uid)
        )


async def delete(uid: uuid.UUID) -> None:
    """Gone at once for every reader; the purge removes the row."""
    async with connection() as conn:
        await conn.execute(
            "UPDATE messaging_messages SET deleted_at = now() WHERE uid = %s AND deleted_at IS NULL", (uid,)
        )


async def mark_spam(uid: uuid.UUID) -> str | None:
    """Blocks the message's sender, by email and by address hash, for its inbox, and deletes it.
    Returns the inbox uid, or None for an unknown message."""
    async with connection() as conn:
        cur = await conn.execute(
            """INSERT INTO messaging_blocked_senders (inbox_uid, email, ip_hash)
               SELECT inbox_uid, sender_email, ip_hash FROM messaging_messages
               WHERE uid = %s AND deleted_at IS NULL AND (sender_email IS NOT NULL OR ip_hash IS NOT NULL)
               RETURNING inbox_uid""",
            (uid,),
        )
        row = await cur.fetchone()
        await conn.execute(
            "UPDATE messaging_messages SET deleted_at = now() WHERE uid = %s AND deleted_at IS NULL", (uid,)
        )
    return row["inbox_uid"] if row else None


async def unread_counts(inbox_uids: list[str]) -> dict[str, int]:
    async with connection() as conn:
        cur = await conn.execute(
            """SELECT inbox_uid, count(*) AS n FROM messaging_messages
               WHERE inbox_uid = ANY(%s) AND status = 'new'
                 AND deleted_at IS NULL AND quarantine_reason IS NULL
               GROUP BY inbox_uid""",
            (list(inbox_uids),),
        )
        counts = {row["inbox_uid"]: row["n"] for row in await cur.fetchall()}
    return {uid: counts.get(uid, 0) for uid in inbox_uids}


async def organizations() -> list[str]:
    """The organizations that hold messages."""
    async with connection() as conn:
        cur = await conn.execute("SELECT DISTINCT org_entry_uid FROM messaging_messages ORDER BY 1")
        return [row["org_entry_uid"] for row in await cur.fetchall()]


async def purge(org_uid: str, *, retention_months: int) -> int:
    """Removes the organization's deleted messages and those older than its retention."""
    async with connection() as conn:
        cur = await conn.execute(
            """DELETE FROM messaging_messages
               WHERE org_entry_uid = %s
                 AND (deleted_at IS NOT NULL OR created_at < now() - make_interval(months => %s))""",
            (org_uid, retention_months),
        )
        return cur.rowcount


async def block_sender(inbox_uid: str, *, email: str | None, ip_hash: str | None) -> None:
    async with connection() as conn:
        await conn.execute(
            "INSERT INTO messaging_blocked_senders (inbox_uid, email, ip_hash) VALUES (%s, %s, %s)",
            (inbox_uid, email, ip_hash),
        )


async def is_blocked(inbox_uid: str, *, email: str | None, ip_hash: str | None) -> bool:
    async with connection() as conn:
        cur = await conn.execute(
            """SELECT EXISTS (SELECT 1 FROM messaging_blocked_senders
                              WHERE inbox_uid = %s AND (email = %s OR ip_hash = %s)) AS blocked""",
            (inbox_uid, email, ip_hash),
        )
        return (await cur.fetchone())["blocked"]


async def replace_disposable_domains(domains: list[str]) -> None:
    async with connection() as conn:
        await conn.execute("DELETE FROM messaging_disposable_domains")
        async with conn.cursor().copy("COPY messaging_disposable_domains (domain) FROM STDIN") as copy:
            for domain in sorted({d.strip().lower() for d in domains if d.strip()}):
                await copy.write_row((domain,))


async def is_disposable(domain: str) -> bool:
    async with connection() as conn:
        cur = await conn.execute(
            "SELECT EXISTS (SELECT 1 FROM messaging_disposable_domains WHERE domain = %s) AS hit",
            (domain.lower(),),
        )
        return (await cur.fetchone())["hit"]


async def replace_blocklist(source: str, *, hosts: list[str], urls: list[str]) -> None:
    """The whole list of one source, in place of what it gave before."""
    async with connection() as conn:
        await conn.execute("DELETE FROM messaging_url_blocklist WHERE source = %s", (source,))
        async with conn.cursor().copy(
            "COPY messaging_url_blocklist (kind, value, source) FROM STDIN"
        ) as copy:
            for host in sorted({h.strip().lower() for h in hosts if h.strip()}):
                await copy.write_row(("host", host, source))
            for url in sorted({u.strip() for u in urls if u.strip()}):
                await copy.write_row(("url", url, source))


def _host_and_parents(host: str) -> list[str]:
    labels = host.split(".")
    return [".".join(labels[i:]) for i in range(len(labels) - 1)]


async def flagged(urls: list[str]) -> set[str]:
    """Those of `urls` on a list: the whole URL, or its host or a parent domain of it."""
    candidates = {url: _host_and_parents((urlsplit(url).hostname or "").lower()) for url in urls}
    hosts = sorted({h for hs in candidates.values() for h in hs})
    async with connection() as conn:
        cur = await conn.execute(
            """SELECT kind, value FROM messaging_url_blocklist
               WHERE (kind = 'host' AND value = ANY(%s)) OR (kind = 'url' AND value = ANY(%s))""",
            (hosts, list(urls)),
        )
        rows = await cur.fetchall()
    bad_hosts = {r["value"] for r in rows if r["kind"] == "host"}
    bad_urls = {r["value"] for r in rows if r["kind"] == "url"}
    return {url for url, hs in candidates.items() if url in bad_urls or bad_hosts.intersection(hs)}
