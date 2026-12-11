"""Inboxes and the site's messaging settings, in Neo4j.

The site's contact inbox hangs on the organization's Entry and is read by the
users a site administrator picks. Only active members of the organization can
be picked: a reader who leaves, or a user of another site, must never receive
its messages. Each reader decides alone whether a notification carries the
message or only says there is one.
"""

import pytest

from messaging.inboxes import (
    Inbox,
    Reader,
    SiteSettings,
    find_site_inbox,
    inbox,
    inboxes_read_by,
    members,
    readers,
    set_site_inbox_readers,
    set_with_body,
    site_inbox,
    site_settings,
    update_inbox,
    update_site_settings,
)

# Neo4j only: no_db keeps the autouse `roles` fixture off Django's database.
pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.no_db]


@pytest.fixture
async def org(neo4j_graph):
    await neo4j_graph.cypher_query(
        """
        CREATE (org:Entry {uid: 'org'})
        CREATE (other:Entry {uid: 'other'})
        CREATE (:User {uid: 'alice', email: 'alice@example.org', name: 'Alice'})
               -[:HAS_ACCESS]->(:Access {active: true, role: 'administrator'})-[:ACCESS_TO]->(org)
        CREATE (:User {uid: 'bob', email: 'bob@example.org', name: 'Bob'})
               -[:HAS_ACCESS]->(:Access {active: true, role: 'staff'})-[:ACCESS_TO]->(org)
        CREATE (:User {uid: 'carol', email: 'carol@example.org', name: 'Carol'})
               -[:HAS_ACCESS]->(:Access {active: false, role: 'staff'})-[:ACCESS_TO]->(org)
        CREATE (:User {uid: 'dave', email: 'dave@example.org', name: 'Dave'})
               -[:HAS_ACCESS]->(:Access {active: true, role: 'staff'})-[:ACCESS_TO]->(other)
        """
    )
    return "org"


def _reader(uid, with_body=False):
    return Reader(uid=uid, email=f"{uid}@example.org", name=uid.capitalize(), with_body=with_body)


async def test_settings_default_until_someone_changes_them(org):
    assert await site_settings(org) == SiteSettings(entry_forms=False, user_inbox=False, retention_months=12)


async def test_a_change_keeps_the_settings_it_does_not_name(org):
    await update_site_settings(org, entry_forms=True)
    await update_site_settings(org, retention_months=6)

    assert await site_settings(org) == SiteSettings(entry_forms=True, user_inbox=False, retention_months=6)


async def test_the_site_inbox_is_created_once_closed_and_public(org):
    first = await site_inbox(org)

    assert first == Inbox(uid=first.uid, kind="site", enabled=False, audience="public", org_uid=org)
    assert await site_inbox(org) == first
    assert await inbox(first.uid) == first


async def test_looking_for_the_site_inbox_creates_nothing(org):
    assert await find_site_inbox(org) is None

    created = await site_inbox(org)

    assert await find_site_inbox(org) == created


async def test_an_unknown_inbox_is_none(org):
    assert await inbox("nope") is None


async def test_an_inbox_is_opened_and_its_audience_changed(org):
    uid = (await site_inbox(org)).uid

    changed = await update_inbox(uid, enabled=True, audience="staff")

    assert (changed.enabled, changed.audience) == (True, "staff")
    assert await inbox(uid) == changed


async def test_the_picked_users_read_the_site_inbox(org):
    uid = (await site_inbox(org)).uid

    await set_site_inbox_readers(org, ["alice", "bob"])

    assert await readers(uid) == [_reader("alice"), _reader("bob")]


async def test_picking_again_replaces_the_readers(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["alice", "bob"])

    await set_site_inbox_readers(org, ["bob"])

    assert await readers(uid) == [_reader("bob")]


async def test_only_active_members_of_the_organization_can_be_picked(org):
    uid = (await site_inbox(org)).uid

    await set_site_inbox_readers(org, ["alice", "carol", "dave", "nobody"])

    assert await readers(uid) == [_reader("alice")]


async def test_a_reader_chooses_to_receive_the_body_and_keeps_that_choice(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["alice", "bob"])

    await set_with_body(uid, "bob", True)
    await set_site_inbox_readers(org, ["bob", "alice"])

    assert await readers(uid) == [_reader("alice"), _reader("bob", with_body=True)]


async def test_only_a_reader_can_set_that_choice(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["alice"])

    with pytest.raises(LookupError):
        await set_with_body(uid, "bob", True)


async def test_the_picker_offers_active_members_matching_the_search(org):
    assert [m.uid for m in await members(org, "")] == ["alice", "bob"]
    assert [m.uid for m in await members(org, "BO")] == ["bob"]
    assert [m.uid for m in await members(org, "alice@exa")] == ["alice"]
    assert await members(org, "carol") == []


async def test_a_user_finds_the_inboxes_they_read(org):
    site = await site_inbox(org)
    await set_site_inbox_readers(org, ["bob"])

    assert await inboxes_read_by("bob") == [site]
    assert await inboxes_read_by("alice") == []
