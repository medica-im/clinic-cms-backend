"""The sitemap lists the facility pages a visitor can open, each with the date its page last changed.

A facility page (/sites/{slug}) shows the place and the entries located there,
so it is listed when at least one entry there is one a visitor can see (active,
public, in a public directory of the site) and its page answers: the facility
sits in a commune of a country, as the page's own lookup requires. Its date is
the latest of the facility's own stamp and those entries' page dates.
"""
import uuid
from datetime import datetime, timezone

import pytest
from neomodel import adb

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "sitemap-facilities-dir"
OTHER_DIRECTORY = "sitemap-facilities-other-dir"


def new_uid():
    return uuid.uuid4().hex


def millis(day: int) -> int:
    return int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
async def graph(neo4j_graph, transactional_db):
    await adb.cypher_query(
        """
        CREATE (:Directory {name: $d}), (:Directory {name: $o})
        CREATE (:Commune {uid: 'sitemap-commune', name_fr: 'Lyon'})
               -[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(:Country {uid: 'sitemap-country'})
        """,
        {"d": DIRECTORY, "o": OTHER_DIRECTORY},
    )


async def add_facility(slug="cabinet", *, updated=1, in_commune=True):
    uid = new_uid()
    await adb.cypher_query(
        """
        CREATE (f:Facility {uid: $uid, updatedAt: $updated}) SET f.slug = $slug
        WITH f MATCH (c:Commune {uid: 'sitemap-commune'})
        FOREACH (_ IN CASE WHEN $in_commune THEN [1] ELSE [] END |
            CREATE (f)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(c))
        """,
        {"uid": uid, "slug": slug, "updated": updated, "in_commune": in_commune},
    )
    return uid


async def add_entry(facility_uid, *, directory=DIRECTORY, updated=1, **props):
    uid = new_uid()
    entry = {"uid": uid, "slug": f"e-{uid[:8]}", "active": True, "access": "anonymous", "updatedAt": updated, **props}
    await adb.cypher_query(
        """
        MATCH (d:Directory {name: $directory}), (f:Facility {uid: $facility})
        CREATE (d)-[:HAS_ENTRY]->(e:Entry) SET e = $entry
        CREATE (e)-[:HAS_EFFECTOR]->(:Effector {uid: $effector, updatedAt: 1})
        CREATE (e)-[:HAS_FACILITY]->(f)
        """,
        {"directory": directory, "facility": facility_uid, "entry": entry, "effector": new_uid()},
    )
    return uid


async def listed(directory=DIRECTORY):
    from directory.entry_dates import sitemap_facilities

    return {row.uid: row for row in await sitemap_facilities(directory)}


class TestWhichFacilitiesAreListed:
    async def test_a_facility_with_a_visible_entry_is_listed_with_its_slug(self, graph):
        facility = await add_facility("cabinet-du-centre")
        await add_entry(facility)

        rows = await listed()

        assert rows[facility].slug == "cabinet-du-centre"

    async def test_a_facility_without_a_slug_is_listed_by_its_uid(self, graph):
        """Its page answers at /sites/{uid}: facilityPageUrl falls back to the uid."""
        facility = await add_facility(None)
        await add_entry(facility)

        rows = await listed()

        assert rows[facility].slug is None

    async def test_a_facility_whose_entries_a_visitor_cannot_see_is_not_listed(self, graph):
        facility = await add_facility()
        await add_entry(facility, active=False)
        await add_entry(facility, access="staff")

        assert await listed() == {}

    async def test_a_facility_of_another_directory_is_not_listed(self, graph):
        facility = await add_facility()
        await add_entry(facility, directory=OTHER_DIRECTORY)

        assert await listed() == {}

    async def test_a_facility_in_no_commune_is_not_listed(self, graph):
        """The page looks the facility up through its commune and country, and answers 404 without them."""
        facility = await add_facility(in_commune=False)
        await add_entry(facility)

        assert await listed() == {}

    async def test_a_facility_with_several_entries_is_listed_once(self, graph):
        facility = await add_facility()
        await add_entry(facility)
        await add_entry(facility)

        rows = await sitemap_rows()

        assert [row.uid for row in rows] == [facility]


async def sitemap_rows(directory=DIRECTORY):
    from directory.entry_dates import sitemap_facilities

    return await sitemap_facilities(directory)


class TestWhenThePageLastChanged:
    async def test_the_facility_own_stamp_counts(self, graph):
        facility = await add_facility(updated=millis(9))
        await add_entry(facility, updated=millis(2))

        assert (await listed())[facility].lastmod == millis(9)

    async def test_an_entry_shown_there_counts(self, graph):
        facility = await add_facility(updated=millis(2))
        await add_entry(facility, updated=millis(4))
        await add_entry(facility, updated=millis(7))

        assert (await listed())[facility].lastmod == millis(7)

    async def test_an_entry_a_visitor_cannot_see_does_not_count(self, graph):
        facility = await add_facility(updated=millis(2))
        await add_entry(facility, updated=millis(3))
        await add_entry(facility, access="staff", updated=millis(20))

        assert (await listed())[facility].lastmod == millis(3)


class TestAsAnEndpoint:
    async def test_it_answers_uid_slug_and_lastmod(self, graph):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from api.routers.sitemap_entries import sitemap_facilities as endpoint

        facility = await add_facility("cabinet", updated=millis(5))
        await add_entry(facility, updated=millis(1))
        with patch("api.routers.sitemap_entries.get_directory", AsyncMock(return_value=SimpleNamespace(name=DIRECTORY))):
            rows = await endpoint(request=SimpleNamespace())

        assert [(row.uid, row.slug, row.lastmod) for row in rows] == [(facility, "cabinet", millis(5))]
