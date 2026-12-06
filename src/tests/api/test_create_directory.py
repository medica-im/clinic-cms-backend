"""Creating a directory makes all of it, or none of it.

A directory is a Neo4j node and three Postgres rows (Directory, Setting,
InputField), tied by a uid, and an `OWNED_BY` edge to the organization's entry.
Each was made by hand or by its own command, so any could be forgotten: the
mental health directory of Lyon 3 had no Setting row, and its cards drew the
main directory's addresses.

`create_directory` makes them together:

* **The owner defaults to the site's organization**: the entry of its active
  Organization, `neomodel_uid`. Another owner (a partner running the directory)
  is given. With neither, nothing is created: an ownerless directory is one the
  settings page shows as "no organization".
* **The cards start where the site's cards were drawn**: the address on a CPTS
  site, a link elsewhere, as migration 0037 gives the directories already there.
* **Neo4j does not roll back with Postgres.** The node is written first and
  removed again if Postgres fails, so a failed creation leaves nothing.
"""
import uuid
from unittest.mock import patch

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

NAME = "created-dir"


@pytest.fixture
async def entry(neo4j_graph):
    """An entry in the graph, the organization's."""
    from neomodel import adb

    uid = uuid.uuid4().hex
    await adb.cypher_query("CREATE (:Entry {uid: $uid, active: true})", {"uid": uid})
    return uid


@pytest.fixture
async def organization(site, entry):
    from facility.models import Category, Organization

    async def make(category="msp", **fields):
        chosen, _ = await Category.objects.aget_or_create(
            name=category, defaults={"formatted_name": category, "definition": "", "slug": category})
        return await Organization.objects.acreate(
            name=f"org-{uuid.uuid4().hex[:8]}", site=site, category=chosen, active=True,
            neomodel_uid=uuid.UUID(entry), **fields)

    return make


async def nodes(name=NAME):
    from neomodel import adb

    rows, _ = await adb.cypher_query(
        "MATCH (d:Directory {name: $name}) RETURN d.uid, d.title", {"name": name}, resolve_objects=False)
    return rows


async def owners(name=NAME):
    from neomodel import adb

    rows, _ = await adb.cypher_query(
        "MATCH (:Directory {name: $name})-[:OWNED_BY]->(e:Entry) RETURN e.uid", {"name": name})
    return sorted(row[0] for row in rows)


async def create(site, **kwargs):
    from directory.creation import create_directory

    return await create_directory(site, NAME, kwargs.pop("display_name", "Annuaire créé"), **kwargs)


class TestWhatIsMade:
    async def test_a_node_and_the_three_rows_tied_by_one_uid(self, site, organization):
        from directory.models import InputField, Setting

        await organization()

        directory = await create(site, presentation="Les professionnels.")

        (uid, _), = await nodes()
        assert directory.uid.hex == uid
        assert (directory.name, directory.display_name, directory.presentation, directory.site_id) == (
            NAME, "Annuaire créé", "Les professionnels.", site.pk)
        assert await Setting.objects.filter(directory=directory).aexists()
        assert await InputField.objects.filter(directory=directory).aexists()

    async def test_its_title_goes_on_the_node(self, site, organization):
        await organization()

        await create(site, title="annuaire santé mentale")

        assert (await nodes())[0][1] == "annuaire santé mentale"

    async def test_no_title_leaves_the_node_without_one(self, site, organization):
        await organization()

        await create(site)

        assert (await nodes())[0][1] is None

    async def test_the_input_fields_are_left_undecided(self, site, organization):
        from directory.models import InputField

        await organization()

        row = await InputField.objects.aget(directory=await create(site))

        assert (row.category, row.commune, row.geocoder, row.search) == (None, None, None, None)


class TestWhoOwnsIt:
    async def test_the_organization_of_the_site_by_default(self, site, organization, entry):
        await organization()

        await create(site)

        assert await owners() == [entry]

    async def test_an_owner_given_wins(self, site, organization, entry, neo4j_graph):
        from neomodel import adb

        other = uuid.uuid4().hex
        await adb.cypher_query("CREATE (:Entry {uid: $uid, active: true})", {"uid": other})
        await organization()

        await create(site, owner_uid=other)

        assert await owners() == [other]

    async def test_an_inactive_organization_is_not_the_owner(self, site, organization):
        from directory.creation import OwnerNotFound
        from facility.models import Organization

        await organization()
        await Organization.objects.filter(site=site).aupdate(active=False)

        with pytest.raises(OwnerNotFound):
            await create(site)

        assert await nodes() == []

    async def test_no_owner_to_default_to_creates_nothing(self, site, neo4j_graph):
        from directory.creation import OwnerNotFound
        from directory.models import Directory

        with pytest.raises(OwnerNotFound):
            await create(site)

        assert await nodes() == []
        assert not await Directory.objects.filter(name=NAME).aexists()

    async def test_an_owner_missing_from_the_graph_creates_nothing(self, site, organization):
        from directory.creation import OwnerNotFound
        from directory.models import Directory

        await organization()

        with pytest.raises(OwnerNotFound):
            await create(site, owner_uid=uuid.uuid4().hex)

        assert await nodes() == []
        assert not await Directory.objects.filter(name=NAME).aexists()


class TestWhatTheCardsShow:
    @pytest.mark.parametrize("category, expected", [("cpts", "address"), ("msp", "link")])
    async def test_the_site_s_own_rule_by_default(self, site, organization, category, expected):
        from directory.models import Setting

        await organization(category)

        directory = await create(site)

        assert (await Setting.objects.aget(directory=directory)).card_address == expected

    async def test_a_choice_given_wins(self, site, organization):
        from directory.models import Setting

        await organization("cpts")

        directory = await create(site, card_address="link")

        assert (await Setting.objects.aget(directory=directory)).card_address == "link"


class TestWhenItGoesWrong:
    async def test_a_name_in_use_is_refused_and_the_first_is_untouched(self, site, organization):
        from directory.creation import DirectoryExists
        from directory.models import Directory

        await organization()
        first = await create(site)

        with pytest.raises(DirectoryExists):
            await create(site, display_name="Autre")

        assert len(await nodes()) == 1
        assert await Directory.objects.filter(name=NAME).acount() == 1
        assert (await Directory.objects.aget(name=NAME)).display_name == first.display_name

    async def test_a_node_without_a_row_is_not_a_free_name(self, site, organization):
        """A node left by a command that stopped halfway: refused, not doubled."""
        from neomodel import adb
        from directory.creation import DirectoryExists

        await organization()
        await adb.cypher_query("CREATE (:Directory {uid: $uid, name: $name})", {"uid": uuid.uuid4().hex, "name": NAME})

        with pytest.raises(DirectoryExists):
            await create(site)

        assert len(await nodes()) == 1

    async def test_a_failure_in_postgres_removes_the_node(self, site, organization):
        from directory.models import Directory, Setting

        await organization()

        with patch.object(Setting, "save", side_effect=RuntimeError("disk full")):
            with pytest.raises(RuntimeError):
                await create(site)

        assert await nodes() == []
        assert not await Directory.objects.filter(name=NAME).aexists()
