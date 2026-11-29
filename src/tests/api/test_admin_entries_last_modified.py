"""The administrative table's "last modified" is the entry page's, computed on the server.

It used to be the later of two dates the browser combined: the node's
`updatedAt` from the cached entries list, up to a day late, and a Postgres date
from this endpoint. Neither saw schedules, the person or the address. The
endpoint now answers one `lastModified`, from the function the sitemap uses
(directory.entry_dates), so the table and the sitemap cannot disagree.
"""
import uuid
from datetime import datetime, timezone

import pytest
from neomodel import adb

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "admin-last-modified-dir"


def new_uid():
    return uuid.uuid4().hex


def millis(day: int) -> int:
    return int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
async def graph(neo4j_graph, transactional_db):
    await adb.cypher_query("CREATE (:Directory {name: $d})", {"d": DIRECTORY})


async def add_entry(slug, *, entry_updated=1, effector_updated=1, facility_updated=1, **props):
    uid = new_uid()
    entry = {"uid": uid, "slug": slug, "active": True, "access": "anonymous", "updatedAt": entry_updated, **props}
    await adb.cypher_query(
        """
        MATCH (d:Directory {name: $directory})
        CREATE (d)-[:HAS_ENTRY]->(e:Entry) SET e = $entry
        CREATE (e)-[:HAS_EFFECTOR]->(:Effector {uid: $effector, updatedAt: $effector_at})
        CREATE (e)-[:HAS_FACILITY]->(:Facility {uid: $facility, updatedAt: $facility_at})
        """,
        {
            "directory": DIRECTORY,
            "entry": entry,
            "effector": new_uid(),
            "facility": new_uid(),
            "effector_at": effector_updated,
            "facility_at": facility_updated,
        },
    )
    return uid


async def admin_rows():
    from api.serializers.admin_entries import get_admin_entries

    return {row.uid: row for row in await get_admin_entries(DIRECTORY)}


class TestTheAdminRowCarriesOneDate:
    async def test_it_is_the_latest_of_the_records_the_page_is_made_of(self, graph):
        uid = await add_entry("e", entry_updated=millis(4), effector_updated=millis(2), facility_updated=millis(3))
        await adb.cypher_query(
            "MATCH (e:Entry {uid: $uid}) CREATE (e)-[:HAS_SCHEDULE]->(:Schedule {uid: $s, updatedAt: $at})",
            {"uid": uid, "s": new_uid(), "at": millis(9)},
        )

        assert (await admin_rows())[uid].lastModified == millis(9)

    async def test_a_phone_email_or_website_edit_counts(self, graph):
        from addressbook.models import Contact, Email

        uid = await add_entry("e", entry_updated=millis(1))
        contact = await Contact.objects.acreate(formatted_name="Test", neomodel_uid=uuid.UUID(uid))
        await Email.objects.acreate(contact=contact, email="a@example.org")

        assert (await admin_rows())[uid].lastModified > millis(1)

    async def test_an_inactive_or_staff_only_entry_has_one_too(self, graph):
        """The table lists every entry of the directory; only the sitemap is limited to public pages."""
        inactive = await add_entry("inactive", active=False, entry_updated=millis(5))
        staff = await add_entry("staff", access="staff", entry_updated=millis(6))

        rows = await admin_rows()

        assert (rows[inactive].lastModified, rows[staff].lastModified) == (millis(5), millis(6))

    async def test_an_entry_never_stamped_has_none_rather_than_a_1970(self, graph):
        uid = await add_entry("e")
        await adb.cypher_query(
            "MATCH (e:Entry {uid: $uid}) OPTIONAL MATCH (e)-[:HAS_EFFECTOR|HAS_FACILITY]->(n) REMOVE e.updatedAt, n.updatedAt",
            {"uid": uid},
        )

        assert (await admin_rows())[uid].lastModified is None

    async def test_it_is_the_date_the_sitemap_gives_the_same_entry(self, graph):
        from directory.entry_dates import sitemap_entries

        uid = await add_entry("same", entry_updated=millis(3), facility_updated=millis(8))

        in_sitemap = {row.slug: row.lastmod for row in await sitemap_entries(DIRECTORY)}

        assert (await admin_rows())[uid].lastModified == in_sitemap["same"] == millis(8)

    async def test_the_old_contact_field_is_gone(self, graph):
        uid = await add_entry("e")

        assert "contactUpdatedAt" not in (await admin_rows())[uid].model_dump()
