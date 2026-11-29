"""The sitemap lists the entries whose page a visitor can open, each with the date its page last changed.

An entry's page is made of several records: the Entry node, its Effector (the
name), its Facility (the address), its Schedules (opening hours) and, in
Postgres, its Contact (phones, emails, websites, social networks, avatar). The
date is computed as the latest of their stamps and never stored: a stored date
has to be written by every path that touches any of them, and the first path
that forgets makes it lie (`contactUpdatedAt` is 0 on every production entry).

This endpoint is not behind the cached `/entries` list: that list does not
carry emails, websites or schedules, so it is rightly not flushed when they
change, and a date read from it would be up to a day late.
"""
import uuid
from datetime import datetime, timezone

import pytest
from neomodel import adb

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "sitemap-dir"
OTHER_DIRECTORY = "sitemap-other-dir"


def new_uid():
    return uuid.uuid4().hex


def millis(day: int) -> int:
    return int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
async def graph(neo4j_graph, transactional_db):
    await adb.cypher_query(
        "CREATE (:Directory {name: $d}), (:Directory {name: $o})", {"d": DIRECTORY, "o": OTHER_DIRECTORY}
    )


async def add_entry(slug, *, directory=DIRECTORY, owner=False, **props):
    """An entry in `directory` with its person and place; `props` override the entry's own."""
    uid = new_uid()
    stamps = {"entry": 1, "effector": 1, "facility": 1}
    for key in stamps:
        stamps[key] = props.pop(f"{key}_updated", stamps[key])
    entry = {"uid": uid, "slug": slug, "active": True, "access": "anonymous", "updatedAt": stamps["entry"], **props}
    await adb.cypher_query(
        """
        MATCH (d:Directory {name: $directory})
        CREATE (d)-[:HAS_ENTRY]->(e:Entry) SET e = $entry
        CREATE (e)-[:HAS_EFFECTOR]->(:Effector {uid: $effector, updatedAt: $effector_at})
        CREATE (e)-[:HAS_FACILITY]->(:Facility {uid: $facility, updatedAt: $facility_at})
        WITH d, e
        FOREACH (_ IN CASE WHEN $owner THEN [1] ELSE [] END | CREATE (d)-[:OWNED_BY]->(e))
        """,
        {
            "directory": directory,
            "entry": entry,
            "effector": new_uid(),
            "facility": new_uid(),
            "effector_at": stamps["effector"],
            "facility_at": stamps["facility"],
            "owner": owner,
        },
    )
    return uid


async def add_schedule(entry_uid, updated_at):
    await adb.cypher_query(
        "MATCH (e:Entry {uid: $uid}) CREATE (e)-[:HAS_SCHEDULE]->(:Schedule {uid: $s, updatedAt: $at})",
        {"uid": entry_uid, "s": new_uid(), "at": updated_at},
    )


async def add_contact(entry_uid, updated_at):
    """The entry's Postgres Contact, stamped by hand: auto_now would give it 'now'."""
    from addressbook.models import Contact

    contact = await Contact.objects.acreate(formatted_name="Test", neomodel_uid=uuid.UUID(entry_uid))
    await Contact.objects.filter(pk=contact.pk).aupdate(
        updatedAt=datetime.fromtimestamp(updated_at / 1000, timezone.utc)
    )
    return contact


async def sitemap_rows(directory=DIRECTORY):
    from directory.entry_dates import sitemap_entries

    return await sitemap_entries(directory)


async def listed(directory=DIRECTORY):
    return {item.slug: item.lastmod for item in await sitemap_rows(directory)}


class TestWhichEntriesAreListed:
    async def test_an_active_public_entry_is_listed_with_its_slug(self, graph):
        await add_entry("a-ipa-01")

        assert set(await listed()) == {"a-ipa-01"}

    async def test_an_entry_never_marked_active_is_not_listed(self, graph):
        await add_entry("never-active", active=None)
        await add_entry("inactive", active=False)

        assert await listed() == {}

    async def test_a_staff_only_entry_is_not_listed(self, graph):
        """Its page answers 404 to the public, and a sitemap error in Search Console is what that costs."""
        await add_entry("staff-only", access="staff")

        assert await listed() == {}

    async def test_an_entry_with_no_access_level_is_public(self, graph):
        uid = await add_entry("no-access")
        await adb.cypher_query("MATCH (e:Entry {uid: $uid}) REMOVE e.access", {"uid": uid})

        assert set(await listed()) == {"no-access"}

    async def test_an_entry_without_a_slug_is_not_listed(self, graph):
        uid = await add_entry("temp")
        await adb.cypher_query("MATCH (e:Entry {uid: $uid}) REMOVE e.slug", {"uid": uid})

        assert await listed() == {}

    async def test_the_directory_owners_entry_is_listed(self, graph):
        """The list leaves it out when the directory says not to list it, but its page is public."""
        await adb.cypher_query("MATCH (d:Directory {name: $d}) SET d.list_owner_entry = false", {"d": DIRECTORY})
        await add_entry("the-syndicate", owner=True)

        assert set(await listed()) == {"the-syndicate"}

    async def test_only_the_asked_directory_is_listed(self, graph):
        await add_entry("here")
        await add_entry("elsewhere", directory=OTHER_DIRECTORY)

        assert set(await listed()) == {"here"}


async def share_an_owner(*directories):
    """Directories of the same organization: they are OWNED_BY one and the same entry."""
    await adb.cypher_query(
        """
        CREATE (o:Entry {uid: $uid})
        WITH o MATCH (d:Directory) WHERE d.name IN $names
        CREATE (d)-[:OWNED_BY]->(o)
        """,
        {"uid": new_uid(), "names": list(directories)},
    )


class TestSeveralPublicDirectoriesOnOneSite:
    """A site's own directory is always public; a sibling of the same organization is when its minimum role is anonymous."""

    async def test_a_public_sibling_directory_is_listed_with_the_own_one(self, graph):
        await share_an_owner(DIRECTORY, OTHER_DIRECTORY)
        await add_entry("here")
        await add_entry("there", directory=OTHER_DIRECTORY)

        assert set(await listed()) == {"here", "there"}

    async def test_a_sibling_with_no_minimum_role_set_is_public(self, graph):
        """Absent means anonymous, as for the list endpoint."""
        await share_an_owner(DIRECTORY, OTHER_DIRECTORY)
        await adb.cypher_query("MATCH (d:Directory {name: $d}) REMOVE d.minimum_role", {"d": OTHER_DIRECTORY})
        await add_entry("there", directory=OTHER_DIRECTORY)

        assert set(await listed()) == {"there"}

    @pytest.mark.parametrize("role", ["staff", "administrator", "superuser"])
    async def test_a_sibling_reserved_to_a_role_is_not_listed(self, graph, role):
        await share_an_owner(DIRECTORY, OTHER_DIRECTORY)
        await adb.cypher_query(
            "MATCH (d:Directory {name: $d}) SET d.minimum_role = $role", {"d": OTHER_DIRECTORY, "role": role}
        )
        await add_entry("here")
        await add_entry("there", directory=OTHER_DIRECTORY)

        assert set(await listed()) == {"here"}

    async def test_a_public_directory_of_another_organization_is_not_listed(self, graph):
        """Public to its own site, not to this one: nothing links the two."""
        await add_entry("here")
        await add_entry("elsewhere", directory=OTHER_DIRECTORY)

        assert set(await listed()) == {"here"}

    async def test_an_entry_in_both_directories_is_listed_once(self, graph):
        await share_an_owner(DIRECTORY, OTHER_DIRECTORY)
        uid = await add_entry("both")
        await adb.cypher_query(
            "MATCH (d:Directory {name: $d}), (e:Entry {uid: $uid}) CREATE (d)-[:HAS_ENTRY]->(e)",
            {"d": OTHER_DIRECTORY, "uid": uid},
        )

        rows = await sitemap_rows()

        assert [row.slug for row in rows] == ["both"]

    async def test_an_entry_of_a_reserved_sibling_that_is_also_in_the_own_directory_is_listed(self, graph):
        await share_an_owner(DIRECTORY, OTHER_DIRECTORY)
        await adb.cypher_query("MATCH (d:Directory {name: $d}) SET d.minimum_role = 'staff'", {"d": OTHER_DIRECTORY})
        uid = await add_entry("both")
        await adb.cypher_query(
            "MATCH (d:Directory {name: $d}), (e:Entry {uid: $uid}) CREATE (d)-[:HAS_ENTRY]->(e)",
            {"d": OTHER_DIRECTORY, "uid": uid},
        )

        assert set(await listed()) == {"both"}


class TestWhenThePageLastChanged:
    async def test_the_entry_own_stamp_counts(self, graph):
        await add_entry("e", entry_updated=millis(5))

        assert await listed() == {"e": millis(5)}

    async def test_the_person_counts(self, graph):
        await add_entry("e", entry_updated=millis(1), effector_updated=millis(6))

        assert (await listed())["e"] == millis(6)

    async def test_the_address_counts(self, graph):
        await add_entry("e", entry_updated=millis(1), facility_updated=millis(7))

        assert (await listed())["e"] == millis(7)

    async def test_the_latest_schedule_counts(self, graph):
        """The trigger stamps a Schedule that is edited, not the entry it hangs off."""
        uid = await add_entry("e", entry_updated=millis(1))
        await add_schedule(uid, millis(8))
        await add_schedule(uid, millis(3))

        assert (await listed())["e"] == millis(8)

    async def test_a_phone_email_or_website_counts_through_the_contact(self, graph):
        uid = await add_entry("e", entry_updated=millis(1))
        await add_contact(uid, millis(9))

        assert (await listed())["e"] == millis(9)

    async def test_the_latest_of_them_wins(self, graph):
        uid = await add_entry("e", entry_updated=millis(4), effector_updated=millis(2), facility_updated=millis(10))
        await add_schedule(uid, millis(3))
        await add_contact(uid, millis(6))

        assert (await listed())["e"] == millis(10)

    async def test_an_old_contact_does_not_pull_the_date_back(self, graph):
        uid = await add_entry("e", entry_updated=millis(12))
        await add_contact(uid, millis(2))

        assert (await listed())["e"] == millis(12)

    async def test_a_stamp_missing_on_a_node_is_not_a_zero_that_wins(self, graph):
        uid = await add_entry("e", entry_updated=millis(5))
        await adb.cypher_query(
            "MATCH (e:Entry {uid: $uid})-[:HAS_EFFECTOR]->(p) REMOVE p.updatedAt", {"uid": uid}
        )

        assert (await listed())["e"] == millis(5)

    @pytest.mark.parametrize(
        "model, fields",
        [
            ("PhoneNumber", {"phone": "+33472000000", "type": "W"}),
            ("Email", {"email": "a@example.org"}),
            ("Website", {"url": "https://example.org"}),
            ("SocialNetwork", {"url": "https://example.org/x"}),
        ],
    )
    async def test_saving_a_child_row_moves_the_date_without_moving_the_contact(self, graph, model, fields):
        """A child's save leaves Contact.updatedAt alone; only a delete moves it (addressbook.models)."""
        from addressbook import models

        uid = await add_entry("e", entry_updated=millis(1))
        contact = await add_contact(uid, millis(1))

        await getattr(models, model).objects.acreate(contact=contact, **fields)

        assert (await listed())["e"] > millis(1)

    async def test_deleting_a_child_row_never_moves_the_date_back(self, graph):
        from addressbook.models import Email

        uid = await add_entry("e", entry_updated=millis(1))
        contact = await add_contact(uid, millis(1))
        email = await Email.objects.acreate(contact=contact, email="a@example.org")
        before = (await listed())["e"]

        await email.adelete()

        assert (await listed())["e"] >= before


class TestAsAnEndpoint:
    async def test_it_answers_each_slug_with_its_lastmod_in_milliseconds(self, graph):
        from unittest.mock import AsyncMock, patch
        from types import SimpleNamespace

        from api.routers.sitemap_entries import sitemap_entries as endpoint

        await add_entry("e", entry_updated=millis(5))
        with patch("api.routers.sitemap_entries.get_directory", AsyncMock(return_value=SimpleNamespace(name=DIRECTORY))):
            rows = await endpoint(request=SimpleNamespace())

        assert [(row.slug, row.lastmod) for row in rows] == [("e", millis(5))]
