"""Inboxes, their readers and the site's messaging settings, in Neo4j.

(org:Entry)<-[:SETTINGS_OF]-(:SiteSettings)
(org:Entry)-[:HAS_CONTACT_INBOX]->(:Inbox {kind: 'site'})-[:READ_BY {withBody}]->(:User)
"""
import uuid
from typing import Literal

from pydantic import BaseModel

from api.graph import read, write

# What may be stored: an inbox set to administrators only before that option went still reads so.
Audience = Literal["public", "staff", "administrator"]
# What may be chosen now: administrators only makes no sense for a form open to visitors or to a team.
ChosenAudience = Literal["public", "staff"]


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


class Recipient(BaseModel):
    """A member who accepts direct messages. Their address is never given to the sender."""
    user_uid: str
    name: str | None
    inbox_uid: str
    # Filled by the endpoint, for staff and above, who may see members' pictures.
    avatar: dict[str, str] | None = None


class Reader(Member):
    # Whether their notifications carry the message, or only say there is one.
    with_body: bool
    # Whether they are emailed at all: on until they turn it off.
    notify: bool = True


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

ENTRY_INBOX = """
MATCH (e:Entry {uid: $entry})
MERGE (e)-[:HAS_INBOX]->(i:Inbox {kind: 'entry'})
ON CREATE SET i.uid = $uid, i.enabled = false, i.audience = 'public', i.orgUid = $org
RETURN i {.*} AS i
"""

FIND_ENTRY_INBOX = """
MATCH (:Entry {uid: $entry})-[:HAS_INBOX]->(i:Inbox {kind: 'entry'})
RETURN i {.*} AS i
"""

# Direct messages are opt out: a member's inbox is created open the first time it is needed, and
# only an active member of the organization has one. One per organization: a member of two has
# two, written to, read and opted out of on each organization's site alone.
USER_INBOX = """
MATCH (u:User {uid: $user})-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(:Entry {uid: $org})
WITH DISTINCT u
MERGE (u)-[:HAS_INBOX]->(i:Inbox {kind: 'user', orgUid: $org})
ON CREATE SET i.uid = $uid, i.enabled = true, i.audience = 'public'
RETURN i {.*} AS i
"""

FIND_USER_INBOX = """
MATCH (:User {uid: $user})-[:HAS_INBOX]->(i:Inbox {kind: 'user', orgUid: $org})
RETURN i {.*} AS i
"""

IS_MEMBER = """
MATCH (u:User {uid: $user})-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(:Entry {uid: $org})
RETURN count(u) AS n
"""

IS_OWNER = """
MATCH (:Entry {uid: $entry})-[:OWNED_BY]->(u:User {uid: $user})
RETURN count(u) AS n
"""

ENTRY_ORIGIN = """
MATCH (e:Entry)-[:HAS_INBOX]->(:Inbox {uid: $uid, kind: 'entry'})
OPTIONAL MATCH (e)-[:HAS_EFFECTOR]->(p:Effector)
OPTIONAL MATCH (e)-[:HAS_EFFECTOR_TYPE]->(t:EffectorType)
OPTIONAL MATCH (e)-[:HAS_FACILITY]->(f:Facility)
RETURN p.name_fr AS effector, t.label_fr AS type, f.name AS facility
"""

# Who reads depends on the kind: the users picked for the site's inbox, the
# entry's owners only (never its creators), the user themselves. A reader's
# choice about notifications is kept on READ_BY, made when they first make it.
READERS = """
MATCH (org:Entry)-[:HAS_CONTACT_INBOX]->(:Inbox {uid: $uid, kind: 'site'})-[r:READ_BY]->(u:User),
      (u)-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(org)
WITH DISTINCT u, r
RETURN u.uid AS uid, u.email AS email, u.name AS name, coalesce(r.withBody, false) AS with_body,
       coalesce(r.notify, true) AS notify
UNION
MATCH (e:Entry)-[:HAS_INBOX]->(i:Inbox {uid: $uid, kind: 'entry'}), (e)-[:OWNED_BY]->(u:User)
OPTIONAL MATCH (i)-[r:READ_BY]->(u)
RETURN u.uid AS uid, u.email AS email, u.name AS name, coalesce(r.withBody, false) AS with_body,
       coalesce(r.notify, true) AS notify
UNION
MATCH (u:User)-[:HAS_INBOX]->(i:Inbox {uid: $uid, kind: 'user'})
OPTIONAL MATCH (i)-[r:READ_BY]->(u)
RETURN u.uid AS uid, u.email AS email, u.name AS name, coalesce(r.withBody, false) AS with_body,
       coalesce(r.notify, true) AS notify
"""

SET_READER_PREFS = """
MATCH (i:Inbox {uid: $uid}), (u:User {uid: $user})
MERGE (i)-[r:READ_BY]->(u)
SET r.withBody = coalesce($with_body, r.withBody), r.notify = coalesce($notify, r.notify)
RETURN count(r) AS set
"""

MEMBERS = """
MATCH (u:User)-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(:Entry {uid: $org})
WHERE $q = '' OR toLower(coalesce(u.name, '')) CONTAINS $q OR toLower(coalesce(u.email, '')) CONTAINS $q
RETURN DISTINCT u.uid AS uid, u.email AS email, u.name AS name
ORDER BY coalesce(name, email), uid
LIMIT 50
"""

# Searched by name only: matching on email would let anyone probe which addresses are members.
# Every active member accepts direct messages until they opt out, so their inbox is created
# open when first listed.
DIRECT_RECIPIENTS = """
MATCH (u:User)-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(:Entry {uid: $org})
WHERE u.uid <> $me AND ($q = '' OR toLower(coalesce(u.name, '')) CONTAINS $q)
WITH DISTINCT u
MERGE (u)-[:HAS_INBOX]->(i:Inbox {kind: 'user', orgUid: $org})
ON CREATE SET i.uid = replace(randomUUID(), '-', ''), i.enabled = true, i.audience = 'public'
WITH u, i WHERE i.enabled = true
RETURN u.uid AS user_uid, u.name AS name, i.uid AS inbox_uid
ORDER BY coalesce(u.name, ''), u.uid
LIMIT 50
"""

INBOXES_READ_BY = """
MATCH (org:Entry)-[:HAS_CONTACT_INBOX]->(i:Inbox {kind: 'site'})-[:READ_BY]->(u:User {uid: $user}),
      (u)-[:HAS_ACCESS]->(:Access {active: true})-[:ACCESS_TO]->(org)
RETURN DISTINCT i {.*} AS i
UNION
MATCH (e:Entry)-[:HAS_INBOX]->(i:Inbox {kind: 'entry'}), (e)-[:OWNED_BY]->(:User {uid: $user})
RETURN i {.*} AS i
UNION
MATCH (:User {uid: $user})-[:HAS_INBOX]->(i:Inbox {kind: 'user'})
RETURN i {.*} AS i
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


async def entry_inbox(entry_uid: str, *, org_uid: str) -> Inbox:
    """The entry's contact inbox, created closed and public the first time."""
    rows = await write(ENTRY_INBOX, entry=entry_uid, uid=uuid.uuid4().hex, org=org_uid)
    if not rows:
        raise LookupError(entry_uid)
    return _inbox(rows[0]["i"])


async def find_entry_inbox(entry_uid: str) -> Inbox | None:
    rows = await read(FIND_ENTRY_INBOX, entry=entry_uid)
    return _inbox(rows[0]["i"]) if rows else None


async def user_inbox(user_uid: str, *, org_uid: str) -> Inbox:
    """The member's own inbox for direct messages, created open the first time (opt out).

    LookupError: not an active member of this organization."""
    rows = await write(USER_INBOX, user=user_uid, uid=uuid.uuid4().hex, org=org_uid)
    if not rows:
        raise LookupError(user_uid)
    return _inbox(rows[0]["i"])


async def find_user_inbox(user_uid: str, *, org_uid: str) -> Inbox | None:
    """The member's own inbox in this organization, if it was ever made."""
    rows = await read(FIND_USER_INBOX, user=user_uid, org=org_uid)
    return _inbox(rows[0]["i"]) if rows else None


async def is_member(user_uid: str, org_uid: str) -> bool:
    """Whether the user is an active member of the organization."""
    rows = await read(IS_MEMBER, user=user_uid, org=org_uid)
    return bool(rows and rows[0]["n"])


async def is_owner(entry_uid: str, user_uid: str) -> bool:
    """Owners only: an entry's creator is not its owner and has no say over its inbox."""
    rows = await read(IS_OWNER, entry=entry_uid, user=user_uid)
    return bool(rows and rows[0]["n"])


async def entry_origin(inbox_uid: str) -> dict[str, str]:
    """Whom an entry inbox is about, as it is now: the person, occupation and place."""
    rows = await read(ENTRY_ORIGIN, uid=inbox_uid)
    return {key: value for key, value in (rows[0] if rows else {}).items() if value}


async def readers(inbox_uid: str) -> list[Reader]:
    rows = await read(READERS, uid=inbox_uid)
    rows.sort(key=lambda row: (row["name"] or row["email"] or "", row["uid"]))
    return [Reader(**row) for row in rows]


async def set_reader_prefs(
    inbox_uid: str, user_uid: str, *, notify: bool | None = None, with_body: bool | None = None
) -> None:
    """Sets the reader's choices that are given, keeps the others. LookupError: that user does not read that inbox."""
    if not any(reader.uid == user_uid for reader in await readers(inbox_uid)):
        raise LookupError((inbox_uid, user_uid))
    await write(SET_READER_PREFS, uid=inbox_uid, user=user_uid, notify=notify, with_body=with_body)


async def members(org_uid: str, query: str) -> list[Member]:
    """The organization's active members whose name or email contains `query`, at most 50."""
    rows = await read(MEMBERS, org=org_uid, q=query.strip().lower())
    return [Member(**row) for row in rows]


async def inboxes_read_by(user_uid: str) -> list[Inbox]:
    found = [_inbox(row["i"]) for row in await read(INBOXES_READ_BY, user=user_uid)]
    return sorted(found, key=lambda i: (i.kind, i.uid))


async def direct_recipients(org_uid: str, asker_uid: str, query: str) -> list[Recipient]:
    """The organization's active members who have not opted out of direct messages, other than the asker."""
    rows = await write(DIRECT_RECIPIENTS, org=org_uid, me=asker_uid, q=query.strip().lower())
    return [Recipient(**row) for row in rows]
