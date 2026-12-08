"""GET /api/v2/directory: the site's directory and its settings, replacing /api/v1/directory/.

The frontend reads it on every page load (the inputs it offers, the setting that
shapes the list) and the sitemap reads `setting.path` and `type_slug` from it.
The body is the one the DRF endpoint answered (test_directory_v1_contract.py,
which goes with that endpoint), plus `card_address`: what a card in the list
shows of the entry's place, a link or the full address.

It is the site's own directory unless `?directory=` names a sibling, and a
sibling is served under the rule that lists its entries: a reserved one is
closed to roles below its minimum.
"""
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

pytestmark = [pytest.mark.asyncio]


@pytest.fixture
async def make_directory(site, transactional_db):
    """A directory with its setting and input fields, on `site`."""
    from directory.models import Directory, InputField, Setting

    async def make(*, on=None, name="annuaire", setting=True, input_field=True, **fields):
        directory = await Directory.objects.acreate(
            name=name,
            display_name=fields.pop("display_name", "Annuaire de santé"),
            presentation=fields.pop("presentation", "Les professionnels de la CPTS."),
            slug=fields.pop("slug", "annuaire"),
            site=on or site,
            postal_codes=fields.pop("postal_codes", ["69003", "69007"]),
            department_default=fields.pop("department_default", True),
            commune_default=fields.pop("commune_default", False),
        )
        if input_field:
            await InputField.objects.acreate(
                directory=directory,
                category=True,
                commune=False,
                department=True,
                facility=False,
                geocoder=True,
                organization=False,
                search=True,
                situation=False,
                tag=None,
            )
        if setting:
            await Setting.objects.acreate(
                directory=directory,
                sort_category=fields.pop("sort_category", Setting.ALPHABETICAL),
                display_facility_organization=None,
                display_association=True,
                list_navigation=fields.pop("list_navigation", False),
                card_address=fields.pop("card_address", Setting.LINK),
                type_slug=True,
                path="/annuaire",
            )
        return directory

    return make


class TestTheDirectoryOfTheSite:
    async def test_the_body_is_the_directory_with_its_input_fields_and_setting(self, client, make_directory):
        await make_directory()

        response = await client.get("/directory")

        assert response.status_code == 200
        assert response.json() == {
            "name": "annuaire",
            "display_name": "Annuaire de santé",
            "title": None,
            "presentation": "Les professionnels de la CPTS.",
            "slug": "annuaire",
            "postal_codes": ["69003", "69007"],
            "inputField": {
                "category": True,
                "commune": False,
                "department": True,
                "facility": False,
                "geocoder": True,
                "organization": False,
                "search": True,
                "situation": False,
                "tag": None,
            },
            "setting": {
                "sort_category_display": "alphabetical",
                "display_facility_organization": None,
                "display_association": True,
                "list_navigation": False,
                "card_address": "link",
                "card_name_and_label": False,
                "type_slug": True,
                "path": "/annuaire",
            },
            "department_default": True,
            "commune_default": False,
            "facet_selectors": [],
        }

    async def test_the_sort_is_named_not_coded(self, client, make_directory):
        """`sort_category_display` carries the label, never the stored "IF"."""
        from directory.models import Setting

        await make_directory(sort_category=Setting.INVERSE_FREQUENCY)

        assert (await client.get("/directory")).json()["setting"]["sort_category_display"] == "inverse_frequency"

    async def test_the_card_shows_what_the_setting_says(self, client, make_directory):
        from directory.models import Setting

        await make_directory(card_address=Setting.ADDRESS, list_navigation=True)

        setting = (await client.get("/directory")).json()["setting"]

        assert setting["card_address"] == "address"
        assert setting["list_navigation"] is True

    async def test_the_slug_is_optional(self, client, make_directory):
        await make_directory(slug=None, postal_codes=None)

        body = (await client.get("/directory")).json()

        assert body["slug"] is None
        assert body["postal_codes"] is None

    async def test_a_directory_without_setting_or_input_fields_has_them_null(self, client, make_directory):
        await make_directory(setting=False, input_field=False)

        response = await client.get("/directory")

        assert response.status_code == 200
        assert response.json()["inputField"] is None
        assert response.json()["setting"] is None

    async def test_it_is_served_without_a_login(self, client, make_directory):
        """The site's directory is public."""
        await make_directory()

        assert (await client.get("/directory")).status_code == 200

    @pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
    async def test_it_only_reads(self, client, make_directory, method):
        await make_directory()

        response = await getattr(client, method)("/directory")

        assert response.status_code == 405


class TestWhichDirectoryAHostGets:
    async def test_a_site_with_no_directory_is_a_404_with_a_detail(self, client, site):
        response = await client.get("/directory")

        assert response.status_code == 404
        assert response.json() == {"detail": "Directory not found"}

    async def test_a_host_that_is_no_site_is_refused(self, client, make_directory):
        await make_directory()

        response = await client.get("/directory", headers={"host": "nowhere.example"})

        assert response.status_code == 403

    async def test_each_site_gets_its_own_directory(self, client, make_directory):
        from django.contrib.sites.models import Site

        other = await Site.objects.acreate(domain="other.test", name="Other")
        await make_directory()
        await make_directory(on=other, name="autre", display_name="Autre annuaire", slug="autre")

        assert (await client.get("/directory")).json()["name"] == "annuaire"
        assert (await client.get("/directory", headers={"host": "other.test"})).json()["name"] == "autre"

    async def test_the_directory_the_organization_names_wins_over_the_others(self, client, make_directory, site):
        """Several directories on a site is allowed once the Organization picks one."""
        from facility.models import Organization

        await make_directory(name="un", display_name="Un", slug="un")
        chosen = await make_directory(name="deux", display_name="Deux", slug="deux")
        await Organization.objects.acreate(name="CPTS", site=site, directory=chosen)

        assert (await client.get("/directory")).json()["name"] == "deux"


class TestASiblingDirectory:
    """`?directory=` goes through the resolver the lists use (test_concerns_endpoint.py, same shape)."""

    def served(self, role, minimum, directory):
        return (
            patch("api.routers.directory.resolve_directory", AsyncMock(return_value=(directory, minimum))),
            patch("api.routers.directory.get_neo4j_role", AsyncMock(return_value=role)),
        )

    async def serve_sibling(self, client, make_directory, role, minimum, **fields):
        from directory.models import Setting

        await make_directory()
        sibling = await make_directory(
            name="sm", display_name="Santé mentale", slug="sm", card_address=Setting.ADDRESS, **fields
        )
        resolve, who = self.served(role, minimum, sibling)
        with resolve, who:
            return await client.get("/directory", params={"directory": "sm"})

    async def test_it_answers_with_the_siblings_own_setting(self, client, make_directory):
        response = await self.serve_sibling(client, make_directory, None, "anonymous")

        assert response.status_code == 200
        assert response.json()["name"] == "sm"
        assert response.json()["setting"]["card_address"] == "address"

    @pytest.mark.parametrize("role", [None, "registered", "anonymous"])
    async def test_a_reserved_one_is_closed_to_the_public(self, client, make_directory, role):
        response = await self.serve_sibling(client, make_directory, role, "staff")

        assert response.status_code == 403

    @pytest.mark.parametrize("role", ["staff", "administrator", "superuser"])
    async def test_a_reserved_one_opens_to_its_roles(self, client, make_directory, role):
        response = await self.serve_sibling(client, make_directory, role, "staff")

        assert response.status_code == 200

    async def test_the_name_is_handed_to_the_resolver(self, client, make_directory):
        sibling = await make_directory(name="sm", display_name="Santé mentale", slug="sm")
        resolve, who = self.served(None, "anonymous", sibling)
        with resolve as resolver, who:
            await client.get("/directory", params={"directory": "sm"})

        assert resolver.await_args.args[1] == "sm"

    async def test_an_unreachable_name_is_a_404(self, client, make_directory):
        await make_directory()
        gone = HTTPException(status_code=404, detail="Directory not found")
        with patch("api.routers.directory.resolve_directory", AsyncMock(side_effect=gone)):
            response = await client.get("/directory", params={"directory": "elsewhere"})

        assert response.status_code == 404
