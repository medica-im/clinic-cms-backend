"""Which facet selectors a directory's list offers: age, access, care levels, audiences, free, anonymous.

Every entry page can record its facets, whatever its directory: an IPA working in a
CSAPA is free and anonymous. Whether the list lets visitors select on them is the
directory's choice. A directory showcasing IPA nurses is not about free or anonymous
care, and a chip there misleads; a mental-health directory is.

None by default: a directory offers a facet selector only once someone enables it,
so a facet recorded on a few entries never surfaces in a list not meant for it.

A property of the Neo4j Directory node, like every new piece of directory data.
Administrators change it as superusers do: it is presentation.
"""
import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "facet-selectors-test-dir"


@pytest.fixture
async def directory(site, transactional_db, neo4j_graph):
    """The directory in both stores, on this site, with no selector enabled."""
    from neomodel import adb
    from directory.models import Directory

    uid = uuid.uuid4().hex
    await adb.cypher_query("CREATE (:Directory {uid: $uid, name: $name})", {"uid": uid, "name": DIRECTORY})
    await Directory.objects.acreate(name=DIRECTORY, display_name=DIRECTORY, presentation="", site=site)
    return uid


@contextmanager
def mock_role(role_name):
    with patch("api.routers.directories.get_neo4j_role", new_callable=AsyncMock, return_value=role_name):
        yield


async def stored():
    from neomodel import adb

    rows, _ = await adb.cypher_query(
        "MATCH (d:Directory {name: $name}) RETURN d.facet_selectors", {"name": DIRECTORY}, resolve_objects=False)
    return rows[0][0]


async def patch_as(client, patch_jwt, jwt, role, uid, body):
    with patch_jwt(jwt), mock_role(role):
        return await client.patch(f"/directories/{uid}", json=body)


class TestWhoMayChangeIt:
    @pytest.mark.parametrize("role", ["administrator", "superuser"])
    async def test_administrators_and_superusers_enable_selectors(
            self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory,
                           {"facet_selectors": ["free", "anonymous"]})

        assert r.status_code == 200
        assert r.json()["facet_selectors"] == ["free", "anonymous"]
        assert await stored() == ["free", "anonymous"]

    @pytest.mark.parametrize("role", ["staff", "registered"])
    async def test_nobody_below_is_refused(self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory, {"facet_selectors": ["free"]})

        assert r.status_code == 403
        assert await stored() is None


class TestWhatItStores:
    async def test_the_list_order_is_kept_whatever_the_order_sent(
            self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                       {"facet_selectors": ["anonymous", "age", "free", "age"]})

        assert await stored() == ["age", "free", "anonymous"]

    async def test_an_unknown_selector_is_refused(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                           {"facet_selectors": ["free", "price"]})

        assert r.status_code == 422
        assert await stored() is None

    async def test_an_empty_list_disables_them_all(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"facet_selectors": ["free"]})

        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"facet_selectors": []})

        assert r.status_code == 200
        assert r.json()["facet_selectors"] == []
        assert await stored() is None

    async def test_a_request_without_it_leaves_it_alone(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"facet_selectors": ["free"]})

        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "annuaire"})

        assert await stored() == ["free"]

    async def test_it_creates_no_setting_row(self, client, patch_jwt, jwt_administrator, directory):
        from directory.models import Setting

        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"facet_selectors": ["free"]})

        assert not await Setting.objects.filter(directory__name=DIRECTORY).aexists()

    async def test_an_unknown_directory_is_not_found(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", uuid.uuid4().hex,
                           {"facet_selectors": ["free"]})

        assert r.status_code == 404


class TestWhoReadsIt:
    async def test_the_settings_page_lists_it(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"facet_selectors": ["free"]})
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        assert {d["name"]: d for d in r.json()}[DIRECTORY]["facet_selectors"] == ["free"]

    async def test_unset_none_is_enabled_on_the_settings_page(self, client, patch_jwt, jwt_administrator, directory):
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        assert {d["name"]: d for d in r.json()}[DIRECTORY]["facet_selectors"] == []

    async def test_the_directory_page_reads_it(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                       {"facet_selectors": ["free", "anonymous"]})

        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["facet_selectors"] == ["free", "anonymous"]

    async def test_unset_none_is_enabled_on_the_directory_page(self, client, directory):
        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["facet_selectors"] == []
