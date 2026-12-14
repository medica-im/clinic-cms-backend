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
    direct_recipients,
    entry_inbox,
    entry_origin,
    find_entry_inbox,
    find_site_inbox,
    find_user_inbox,
    inbox,
    inboxes_read_by,
    is_member,
    members,
    readers,
    set_site_inbox_readers,
    set_reader_prefs,
    site_inbox,
    site_settings,
    update_inbox,
    update_site_settings,
    user_inbox,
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


def _reader(uid, with_body=False, notify=True):
    return Reader(uid=uid, email=f"{uid}@example.org", name=uid.capitalize(), with_body=with_body, notify=notify)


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

    await set_reader_prefs(uid, "bob", with_body=True)
    await set_site_inbox_readers(org, ["bob", "alice"])

    assert await readers(uid) == [_reader("alice"), _reader("bob", with_body=True)]


async def test_a_reader_is_emailed_until_they_turn_it_off_and_that_choice_is_kept(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["alice", "bob"])

    await set_reader_prefs(uid, "bob", notify=False)
    await set_site_inbox_readers(org, ["bob", "alice"])

    assert await readers(uid) == [_reader("alice"), _reader("bob", notify=False)]


async def test_the_two_choices_are_kept_apart(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["bob"])

    await set_reader_prefs(uid, "bob", with_body=True)
    await set_reader_prefs(uid, "bob", notify=False)

    assert await readers(uid) == [_reader("bob", with_body=True, notify=False)]


async def test_only_a_reader_can_set_that_choice(org):
    uid = (await site_inbox(org)).uid
    await set_site_inbox_readers(org, ["alice"])

    with pytest.raises(LookupError):
        await set_reader_prefs(uid, "bob", with_body=True)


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


@pytest.fixture
async def entries(org, neo4j_graph):
    """An entry owned by alice and created by bob, one nobody owns, and a person to describe them."""
    await neo4j_graph.cypher_query(
        """
        MATCH (alice:User {uid: 'alice'}), (bob:User {uid: 'bob'})
        CREATE (owned:Entry {uid: 'owned', active: true})
        CREATE (owned)-[:OWNED_BY]->(alice)
        CREATE (owned)-[:CREATED_BY]->(bob)
        CREATE (orphan:Entry {uid: 'orphan', active: true})
        CREATE (orphan)-[:CREATED_BY]->(bob)
        CREATE (owned)-[:HAS_EFFECTOR]->(:Effector {name_fr: 'Marie Durand'})
        CREATE (owned)-[:HAS_EFFECTOR_TYPE]->(:EffectorType {label_fr: 'médecin généraliste'})
        CREATE (owned)-[:HAS_FACILITY]->(:Facility {name: 'MSP de Vedène'})
        """
    )


async def test_an_entry_inbox_is_created_once_closed_and_public(entries):
    first = await entry_inbox("owned", org_uid="org")

    assert first == Inbox(uid=first.uid, kind="entry", enabled=False, audience="public", org_uid="org")
    assert await entry_inbox("owned", org_uid="org") == first
    assert await find_entry_inbox("owned") == first
    assert await find_entry_inbox("orphan") is None


async def test_an_entry_inbox_is_read_by_the_entrys_owners_never_its_creators(entries):
    inbox_ = await entry_inbox("owned", org_uid="org")

    assert await readers(inbox_.uid) == [_reader("alice")]


async def test_an_entry_nobody_owns_has_no_reader_even_with_a_creator(entries):
    inbox_ = await entry_inbox("orphan", org_uid="org")

    assert await readers(inbox_.uid) == []


async def test_an_owner_reads_their_entry_inbox_and_a_creator_does_not(entries):
    inbox_ = await entry_inbox("owned", org_uid="org")

    assert [i.uid for i in await inboxes_read_by("alice")] == [inbox_.uid]
    assert await inboxes_read_by("bob") == []


async def test_an_owner_chooses_alone_whether_notifications_carry_the_message(entries):
    inbox_ = await entry_inbox("owned", org_uid="org")

    await set_reader_prefs(inbox_.uid, "alice", with_body=True)

    assert await readers(inbox_.uid) == [_reader("alice", with_body=True)]
    with pytest.raises(LookupError):
        await set_reader_prefs(inbox_.uid, "bob", with_body=True)


async def test_an_owner_turns_email_off_for_one_entry_only(entries):
    inbox_ = await entry_inbox("owned", org_uid="org")

    await set_reader_prefs(inbox_.uid, "alice", notify=False)

    assert await readers(inbox_.uid) == [_reader("alice", notify=False)]


async def test_a_member_turns_email_off_for_their_internal_messages(org):
    mine = await user_inbox("alice", org_uid="org")

    await set_reader_prefs(mine.uid, "alice", notify=False, with_body=True)

    assert await readers(mine.uid) == [_reader("alice", with_body=True, notify=False)]


async def test_an_entry_message_says_which_person_occupation_and_place_it_is_for(entries):
    inbox_ = await entry_inbox("owned", org_uid="org")

    assert await entry_origin(inbox_.uid) == {
        "effector": "Marie Durand",
        "type": "médecin généraliste",
        "facility": "MSP de Vedène",
    }


async def test_a_user_inbox_belongs_to_that_user_alone_and_accepts_messages_until_they_opt_out(org):
    mine = await user_inbox("alice", org_uid="org")

    assert mine == Inbox(uid=mine.uid, kind="user", enabled=True, audience="public", org_uid="org")
    assert await user_inbox("alice", org_uid="org") == mine
    assert await find_user_inbox("alice", org_uid="org") == mine
    assert await find_user_inbox("bob", org_uid="org") is None
    assert await readers(mine.uid) == [_reader("alice")]
    assert [i.uid for i in await inboxes_read_by("alice")] == [mine.uid]


async def test_a_member_is_one_with_an_active_access_to_that_organization(org):
    assert await is_member("bob", "org")
    assert not await is_member("carol", "org")  # access no longer active
    assert not await is_member("dave", "org")  # a member of another organization
    assert await is_member("dave", "other")
    assert not await is_member("ghost", "org")


async def test_only_an_active_member_of_the_organization_has_a_user_inbox(org):
    for uid in ("carol", "dave", "ghost"):
        with pytest.raises(LookupError):
            await user_inbox(uid, org_uid="org")


async def test_a_reader_whose_access_ends_stops_reading_the_site_inbox(org, neo4j_graph):
    contact = await site_inbox(org)
    await set_site_inbox_readers(org, ["alice", "bob"])

    await neo4j_graph.cypher_query(
        "MATCH (:User {uid: 'alice'})-[:HAS_ACCESS]->(a:Access) SET a.active = false"
    )

    assert await readers(contact.uid) == [_reader("bob")]
    assert await inboxes_read_by("alice") == []


async def test_every_active_member_is_a_recipient_until_they_opt_out_never_the_asker(org):
    assert [r.name for r in await direct_recipients("org", "alice", "")] == ["Bob"]
    assert [r.name for r in await direct_recipients("org", "bob", "")] == ["Alice"]

    await update_inbox((await user_inbox("alice", org_uid="org")).uid, enabled=False)

    assert await direct_recipients("org", "bob", "") == []


async def test_opting_out_of_internal_messages_leaves_the_entry_and_site_forms_alone(org, entries):
    await update_inbox((await user_inbox("alice", org_uid="org")).uid, enabled=False)
    await set_site_inbox_readers(org, ["alice"])
    owned = await entry_inbox("owned", org_uid="org")
    await update_inbox(owned.uid, enabled=True)

    assert [r.uid for r in await readers((await site_inbox(org)).uid)] == ["alice"]
    assert [r.uid for r in await readers(owned.uid)] == ["alice"]
    assert "alice" in [m.uid for m in await members(org, "")]
    assert await direct_recipients("org", "bob", "") == []


async def test_a_recipient_comes_with_an_open_inbox_to_write_to(org):
    (recipient,) = await direct_recipients("org", "bob", "")

    mine = await find_user_inbox("alice", org_uid="org")
    assert recipient.inbox_uid == mine.uid and mine.enabled is True


async def test_a_member_without_active_access_or_on_another_site_is_never_offered(org):
    names = [r.name for r in await direct_recipients("org", "alice", "")]

    assert names == ["Bob"]


async def test_recipients_are_searched_by_name_only_so_no_email_can_be_probed(org):
    assert [r.name for r in await direct_recipients("org", "carol", "ali")] == ["Alice"]
    assert await direct_recipients("org", "carol", "alice@example.org") == []


# Each organization's messaging is sealed off from the others': a member of two organizations has
# one direct inbox in each, written to, read, opted out of and listed for that organization alone.


async def _member_of_both(neo4j_graph, uid="alice"):
    await neo4j_graph.cypher_query(
        """
        MATCH (u:User {uid: $uid}), (other:Entry {uid: 'other'})
        CREATE (u)-[:HAS_ACCESS]->(:Access {active: true, role: 'staff'})-[:ACCESS_TO]->(other)
        """,
        {"uid": uid},
    )


async def test_a_member_of_two_organizations_has_a_direct_inbox_in_each(org, neo4j_graph):
    await _member_of_both(neo4j_graph)

    here = await user_inbox("alice", org_uid="org")
    there = await user_inbox("alice", org_uid="other")

    assert here.uid != there.uid
    assert (here.org_uid, there.org_uid) == ("org", "other")
    assert await find_user_inbox("alice", org_uid="org") == here
    assert await find_user_inbox("alice", org_uid="other") == there


async def test_opting_out_in_one_organization_leaves_the_other_alone(org, neo4j_graph):
    await _member_of_both(neo4j_graph)
    await update_inbox((await user_inbox("alice", org_uid="org")).uid, enabled=False)

    assert [r.name for r in await direct_recipients("org", "bob", "")] == []
    assert [r.name for r in await direct_recipients("other", "dave", "")] == ["Alice"]


async def test_a_recipient_is_offered_with_their_inbox_of_that_organization(org, neo4j_graph):
    await _member_of_both(neo4j_graph)

    (here,) = await direct_recipients("org", "bob", "")
    (there,) = [r for r in await direct_recipients("other", "dave", "") if r.user_uid == "alice"]

    assert here.inbox_uid == (await find_user_inbox("alice", org_uid="org")).uid
    assert there.inbox_uid == (await find_user_inbox("alice", org_uid="other")).uid


async def test_the_superuser_of_each_organization_is_offered_in_each(org, neo4j_graph):
    """Members write to them about a technical problem, on any site they look after."""
    await neo4j_graph.cypher_query(
        """
        MATCH (org:Entry {uid: 'org'}), (other:Entry {uid: 'other'})
        CREATE (sam:User {uid: 'sam', email: 'sam@example.org', name: 'Sam'})
        CREATE (sam)-[:HAS_ACCESS]->(:Access {active: true, role: 'superuser'})-[:ACCESS_TO]->(org)
        CREATE (sam)-[:HAS_ACCESS]->(:Access {active: true, role: 'superuser'})-[:ACCESS_TO]->(other)
        """
    )

    here = [r for r in await direct_recipients("org", "bob", "") if r.name == "Sam"]
    there = [r for r in await direct_recipients("other", "dave", "") if r.name == "Sam"]

    assert len(here) == len(there) == 1
    assert here[0].inbox_uid != there[0].inbox_uid
