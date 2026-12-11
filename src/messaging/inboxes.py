"""Inboxes, their readers and the site's messaging settings, in Neo4j.

(org:Entry)<-[:SETTINGS_OF]-(:SiteSettings)
(org:Entry)-[:HAS_CONTACT_INBOX]->(:Inbox {kind: 'site'})-[:READ_BY {withBody}]->(:User)
"""
import uuid
from typing import Literal

from pydantic import BaseModel

from api.graph import read, write

Audience = Literal["public", "staff", "administrator"]


class SiteSettings(BaseModel):
    entry_forms: bool = False
    user_inbox: bool = False
    retention_months: int = 12


class Inbox(BaseModel):
    uid: str
    kind: Literal["site", "entry", "user"]
    enabled: bool
    audience: Audience
    org_uid: str


class Member(BaseModel):
    uid: str
    email: str | None
    name: str | None


class Reader(Member):
    # Whether their notifications carry the message, or only say there is one.
    with_body: bool


_SETTINGS_KEYS = {"entry_forms": "entryForms", "user_inbox": "userInbox", "retention_months": "retentionMonths"}

SITE_SETTINGS = """
MATCH (:Entry {uid: $org})<-[:SETTINGS_OF]-(s:SiteSettings)
RETURN s {.*} AS s
"""

UPDATE_SITE_SETTINGS = """
MATCH (org:Entry {uid: $org})
MERGE (s:SiteSettings)-[:SETTINGS_OF]->(org)
SET s += $changes
RETURN s {.*} AS s
"""

SITE_INBOX = """
MATCH (org:Entry {uid: $org})
MERGE (org)-[:HAS_CONTACT_INBOX]->(i:Inbox {kind: 'site'})
ON CREATE SET i.uid = $uid, i.enabled = false, i.audience = 'public', i.orgUid = $org
RETURN i {.*} AS i
"""

FIND_SITE_INBOX = """
MATCH (:Entry {uid: $org})-[:HAS_CONTACT_INBOX]->(i:Inbox)
RETURN i {.*} AS i
"""

INBOX = """
MATCH (i:Inbox {uid: $uid})
RETURN i {.*} AS i
"""

UPDATE_INBOX = """
MATCH (i:Inbox {uid: $uid})
SET i += $changes
RETURN i {.*} AS i
"""

SET_SITE_INBOX_READERS = """
MATCH (org:Entry {uid: $org})-[:HAS_CONTACT_INBOX]->(i:Inbox)
OPTIONAL MATCH (i)-[gone:READ_BY]->(u:User)
WHERE NOT u.uid IN $users
DELETE gone
WITH DISTINCT org, i
UNWIND $users AS user
MATCH (u:User {uid: user})-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(org)
MERGE (i)-[r:READ_BY]->(u)
ON CREATE SET r.withBody = false
"""

READERS = """
MATCH (:Inbox {uid: $uid})-[r:READ_BY]->(u:User)
RETURN u.uid AS uid, u.email AS email, u.name AS name, coalesce(r.withBody, false) AS with_body
ORDER BY coalesce(u.name, u.email), u.uid
"""

SET_WITH_BODY = """
MATCH (:Inbox {uid: $uid})-[r:READ_BY]->(:User {uid: $user})
SET r.withBody = $with_body
RETURN count(r) AS set
"""

MEMBERS = """
MATCH (u:User)-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(:Entry {uid: $org})
WHERE $q = '' OR toLower(coalesce(u.name, '')) CONTAINS $q OR toLower(coalesce(u.email, '')) CONTAINS $q
RETURN DISTINCT u.uid AS uid, u.email AS email, u.name AS name
ORDER BY coalesce(name, email), uid
LIMIT 50
"""

INBOXES_READ_BY = """
MATCH (i:Inbox)-[:READ_BY]->(:User {uid: $user})
RETURN i {.*} AS i
ORDER BY i.kind, i.uid
"""


def _inbox(props: dict) -> Inbox:
    return Inbox(
        uid=props["uid"],
        kind=props["kind"],
        enabled=props.get("enabled", False),
        audience=props.get("audience", "public"),
        org_uid=props["orgUid"],
    )


def _settings(props: dict) -> SiteSettings:
    return SiteSettings(**{key: props[name] for key, name in _SETTINGS_KEYS.items() if name in props})


async def site_settings(org_uid: str) -> SiteSettings:
    rows = await read(SITE_SETTINGS, org=org_uid)
    return _settings(rows[0]["s"]) if rows else SiteSettings()


async def update_site_settings(org_uid: str, **changes) -> SiteSettings:
    """Only the settings named change. LookupError: no such organization."""
    rows = await write(
        UPDATE_SITE_SETTINGS, org=org_uid, changes={_SETTINGS_KEYS[k]: v for k, v in changes.items()}
    )
    if not rows:
        raise LookupError(org_uid)
    return _settings(rows[0]["s"])


async def site_inbox(org_uid: str) -> Inbox:
    """The organization's contact inbox, created closed and public the first time."""
    rows = await write(SITE_INBOX, org=org_uid, uid=uuid.uuid4().hex)
    if not rows:
        raise LookupError(org_uid)
    return _inbox(rows[0]["i"])


async def find_site_inbox(org_uid: str) -> Inbox | None:
    """The organization's contact inbox if it has one; never creates it."""
    rows = await read(FIND_SITE_INBOX, org=org_uid)
    return _inbox(rows[0]["i"]) if rows else None


async def inbox(uid: str) -> Inbox | None:
    rows = await read(INBOX, uid=uid)
    return _inbox(rows[0]["i"]) if rows else None


async def update_inbox(uid: str, *, enabled: bool | None = None, audience: Audience | None = None) -> Inbox:
    changes = {k: v for k, v in {"enabled": enabled, "audience": audience}.items() if v is not None}
    rows = await write(UPDATE_INBOX, uid=uid, changes=changes)
    if not rows:
        raise LookupError(uid)
    return _inbox(rows[0]["i"])


async def set_site_inbox_readers(org_uid: str, user_uids: list[str]) -> list[Reader]:
    """The users who read the site inbox, among the organization's active members.

    Anyone else in `user_uids` is left out. A reader kept keeps their choices."""
    inbox_uid = (await site_inbox(org_uid)).uid
    await write(SET_SITE_INBOX_READERS, org=org_uid, users=list(user_uids))
    return await readers(inbox_uid)


async def readers(inbox_uid: str) -> list[Reader]:
    return [Reader(**row) for row in await read(READERS, uid=inbox_uid)]


async def set_with_body(inbox_uid: str, user_uid: str, with_body: bool) -> None:
    """LookupError: that user does not read that inbox."""
    rows = await write(SET_WITH_BODY, uid=inbox_uid, user=user_uid, with_body=with_body)
    if not rows or rows[0]["set"] == 0:
        raise LookupError((inbox_uid, user_uid))


async def members(org_uid: str, query: str) -> list[Member]:
    """The organization's active members whose name or email contains `query`, at most 50."""
    rows = await read(MEMBERS, org=org_uid, q=query.strip().lower())
    return [Member(**row) for row in rows]


async def inboxes_read_by(user_uid: str) -> list[Inbox]:
    return [_inbox(row["i"]) for row in await read(INBOXES_READ_BY, user=user_uid)]
