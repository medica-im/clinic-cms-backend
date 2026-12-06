"""A directory's title: what its page calls it ("annuaire santé mentale").

Distinct from `display_name`, the back-office label that tells directories
apart across sites (unique, with the organization in it): the title is the
page's own heading and <title>, and the page already appends the organization.

A property of the Neo4j Directory node, like every new piece of directory data.
Administrators change it as superusers do: it is presentation. Blank removes it,
and the page falls back to the display name.
"""
import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "title-test-dir"


@pytest.fixture
async def directory(site, transactional_db, neo4j_graph):
    """The directory in both stores, on this site, without a title."""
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
        "MATCH (d:Directory {name: $name}) RETURN d.title", {"name": DIRECTORY}, resolve_objects=False)
    return rows[0][0]


async def patch_as(client, patch_jwt, jwt, role, uid, body):
    with patch_jwt(jwt), mock_role(role):
        return await client.patch(f"/directories/{uid}", json=body)


class TestWhoMayChangeIt:
    @pytest.mark.parametrize("role", ["administrator", "superuser"])
    async def test_administrators_and_superusers_set_it(self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory,
                           {"title": "annuaire santé mentale"})

        assert r.status_code == 200
        assert r.json()["title"] == "annuaire santé mentale"
        assert await stored() == "annuaire santé mentale"

    @pytest.mark.parametrize("role", ["staff", "registered"])
    async def test_nobody_below_is_refused(self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory, {"title": "annuaire"})

        assert r.status_code == 403
        assert await stored() is None


class TestWhatItStores:
    async def test_surrounding_spaces_are_dropped(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                       {"title": "  annuaire santé mentale "})

        assert await stored() == "annuaire santé mentale"

    @pytest.mark.parametrize("blank", ["", "   "])
    async def test_a_blank_title_removes_it(self, client, patch_jwt, jwt_administrator, directory, blank):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "annuaire"})

        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": blank})

        assert r.status_code == 200
        assert r.json()["title"] is None
        assert await stored() is None

    async def test_a_title_too_long_is_refused(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "a" * 121})

        assert r.status_code == 422
        assert await stored() is None

    async def test_a_request_without_it_leaves_it_alone(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "annuaire"})

        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"list_navigation": True})

        assert await stored() == "annuaire"

    async def test_it_creates_no_setting_row(self, client, patch_jwt, jwt_administrator, directory):
        from directory.models import Setting

        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "annuaire"})

        assert not await Setting.objects.filter(directory__name=DIRECTORY).aexists()

    async def test_an_unknown_directory_is_not_found(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", uuid.uuid4().hex,
                           {"title": "annuaire"})

        assert r.status_code == 404


class TestWhoReadsIt:
    async def test_the_settings_page_lists_it(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"title": "annuaire"})
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        assert {d["name"]: d for d in r.json()}[DIRECTORY]["title"] == "annuaire"

    async def test_unset_it_is_null_on_the_settings_page(self, client, patch_jwt, jwt_administrator, directory):
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        assert {d["name"]: d for d in r.json()}[DIRECTORY]["title"] is None

    async def test_the_directory_page_reads_it(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                       {"title": "annuaire santé mentale"})

        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["title"] == "annuaire santé mentale"

    async def test_unset_it_is_null_on_the_directory_page(self, client, directory):
        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["title"] is None
