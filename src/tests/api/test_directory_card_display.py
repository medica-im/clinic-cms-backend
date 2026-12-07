"""How a directory's cards show an entry's place: a link, or the full address with or without map buttons.

Both are settings of the directory (`Setting.card_address`, `Setting.list_navigation`),
changed from its page in "Annuaires" by administrators as well as superusers:
they are presentation, with nothing to hide or expose. The two switches that do
decide who sees what (the owner's entry, the minimum role) stay superusers'.

A request carrying both kinds is refused whole. Applying the part an
administrator may change and dropping the rest would answer 200 to a request
that was not carried out.

A directory made in Neo4j may have no Setting row; changing it creates one.
"""
import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

DIRECTORY = "card-test-dir"


@pytest.fixture
async def directory(site, transactional_db, neo4j_graph):
    """The directory in both stores, on this site, with its Setting row."""
    from neomodel import adb
    from directory.models import Directory, Setting

    uid = uuid.uuid4().hex
    await adb.cypher_query("CREATE (:Directory {uid: $uid, name: $name})", {"uid": uid, "name": DIRECTORY})
    row = await Directory.objects.acreate(name=DIRECTORY, display_name=DIRECTORY, presentation="", site=site)
    await Setting.objects.acreate(directory=row)
    return uid


@contextmanager
def mock_role(role_name):
    with patch("api.routers.directories.get_neo4j_role", new_callable=AsyncMock, return_value=role_name):
        yield


async def stored():
    from directory.models import Setting

    setting = await Setting.objects.aget(directory__name=DIRECTORY)
    return setting.card_address, setting.list_navigation


async def patch_as(client, patch_jwt, jwt, role, uid, body):
    with patch_jwt(jwt), mock_role(role):
        return await client.patch(f"/directories/{uid}", json=body)


class TestWhoMayChangeIt:
    @pytest.mark.parametrize("role", ["administrator", "superuser"])
    async def test_administrators_and_superusers_change_both(self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory,
                           {"card_address": "address", "list_navigation": True})

        assert r.status_code == 200
        assert (r.json()["card_address"], r.json()["list_navigation"]) == ("address", True)
        assert await stored() == ("address", True)

    @pytest.mark.parametrize("role", ["staff", "registered"])
    async def test_nobody_below_is_refused(self, client, patch_jwt, jwt_administrator, directory, role):
        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory, {"card_address": "address"})

        assert r.status_code == 403
        assert await stored() == ("link", False)

    async def test_anonymous_is_refused(self, client, directory):
        r = await client.patch(f"/directories/{directory}", json={"card_address": "address"})

        assert r.status_code == 401

    @pytest.mark.parametrize("body", [{"list_owner_entry": False}, {"minimum_role": "staff"}])
    async def test_an_administrator_still_may_not_touch_the_two_switches_of_who_sees_what(
            self, client, patch_jwt, jwt_administrator, directory, body):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, body)

        assert r.status_code == 403

    async def test_a_request_mixing_both_kinds_is_refused_whole(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory,
                           {"card_address": "address", "list_owner_entry": False})

        assert r.status_code == 403
        assert await stored() == ("link", False)


class TestWhatItChanges:
    async def test_the_page_lists_the_current_values(self, client, patch_jwt, jwt_administrator, directory):
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        row = {d["name"]: d for d in r.json()}[DIRECTORY]
        assert (row["card_address"], row["list_navigation"]) == ("link", False)

    async def test_one_field_leaves_the_other_alone(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"list_navigation": True})
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_address": "address"})

        assert (r.json()["card_address"], r.json()["list_navigation"]) == ("address", True)

    async def test_the_site_reads_it_back_from_the_directory_endpoint(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_address": "address"})

        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["setting"]["card_address"] == "address"

    async def test_an_unknown_value_is_refused(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_address": "map"})

        assert r.status_code == 422
        assert await stored() == ("link", False)

    async def test_a_directory_without_a_setting_row_gets_one(self, client, patch_jwt, jwt_administrator, directory):
        from directory.models import Setting

        await Setting.objects.filter(directory__name=DIRECTORY).adelete()

        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_address": "address"})

        assert r.status_code == 200
        assert await stored() == ("address", False)

    async def test_without_a_row_the_page_shows_the_defaults(self, client, patch_jwt, jwt_administrator, directory):
        from directory.models import Setting

        await Setting.objects.filter(directory__name=DIRECTORY).adelete()
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        row = {d["name"]: d for d in r.json()}[DIRECTORY]
        assert (row["card_address"], row["list_navigation"]) == ("link", False)

    async def test_an_unknown_directory_is_not_found(self, client, patch_jwt, jwt_administrator, directory):
        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", uuid.uuid4().hex,
                           {"card_address": "address"})

        assert r.status_code == 404


class TestNameAndLabel:
    """`Setting.card_name_and_label`: the card titles an entry with its label and shows the full name under it, when both exist and differ.

    Off, a card keeps its old rule: the label stands in for a name over 30 characters.
    """

    @pytest.mark.parametrize("role", ["administrator", "superuser"])
    async def test_administrators_and_superusers_change_it(self, client, patch_jwt, jwt_administrator, directory, role):
        from directory.models import Setting

        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory, {"card_name_and_label": True})

        assert r.status_code == 200
        assert r.json()["card_name_and_label"] is True
        assert (await Setting.objects.aget(directory__name=DIRECTORY)).card_name_and_label is True

    @pytest.mark.parametrize("role", ["staff", "registered"])
    async def test_nobody_below_is_refused(self, client, patch_jwt, jwt_administrator, directory, role):
        from directory.models import Setting

        r = await patch_as(client, patch_jwt, jwt_administrator, role, directory, {"card_name_and_label": True})

        assert r.status_code == 403
        assert (await Setting.objects.aget(directory__name=DIRECTORY)).card_name_and_label is False

    async def test_it_starts_off(self, client, patch_jwt, jwt_administrator, directory):
        with patch_jwt(jwt_administrator), mock_role("administrator"):
            r = await client.get("/directories")

        assert {d["name"]: d for d in r.json()}[DIRECTORY]["card_name_and_label"] is False

    async def test_it_leaves_the_address_settings_alone(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_address": "address"})
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_name_and_label": True})

        assert await stored() == ("address", False)

    async def test_the_site_reads_it_back_from_the_directory_endpoint(self, client, patch_jwt, jwt_administrator, directory):
        await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_name_and_label": True})

        r = await client.get("/directory", params={"directory": DIRECTORY})

        assert r.json()["setting"]["card_name_and_label"] is True

    async def test_a_directory_without_a_setting_row_gets_one(self, client, patch_jwt, jwt_administrator, directory):
        from directory.models import Setting

        await Setting.objects.filter(directory__name=DIRECTORY).adelete()

        r = await patch_as(client, patch_jwt, jwt_administrator, "administrator", directory, {"card_name_and_label": True})

        assert r.status_code == 200
        assert (await Setting.objects.aget(directory__name=DIRECTORY)).card_name_and_label is True
