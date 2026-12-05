"""The registered name of an entry that is a legal unit, and its legal form.

Like the SIREN it comes from the company register and is a claim about legal
identity, so only administrators and superusers write it. It is not the entry's
name (an Effector property, shared by every directory) nor its label: a service has
no registered name of its own, and the register often spells a bare acronym in
capitals. Stored on the Entry node, returned with it, removed by sending null.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.serializers.entries import update_entry
from api.serializers.fullentry import add_entries_around
from api.types.entry import EntryPatch

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

APSYTUDE = {"legal_name": "APSYTUDE", "legal_form": "5458"}


@pytest.fixture
async def graph(neo4j_graph):
    """A porteur, and a service it runs."""
    await neo4j_graph.cypher_query(
        """
        CREATE (p:Entry {uid: 'porteur', active: true, access: 'anonymous'})
        CREATE (s:Entry {uid: 'service', active: true, access: 'anonymous'})
        CREATE (s)-[:RUN_BY]->(p)
        """
    )
    return neo4j_graph


async def patch_entry(uid, body, role):
    with (
        patch("api.serializers.entries.get_neo4j_role", AsyncMock(return_value=role)),
        patch("api.serializers.entries.get_site_from_request", AsyncMock(return_value=SimpleNamespace())),
        patch("api.serializers.entries.clear_cache", AsyncMock()),
    ):
        return await update_entry(uid, EntryPatch(**body), SimpleNamespace(), {"sub": "someone"})


async def stored(adb):
    rows, _ = await adb.cypher_query("MATCH (e:Entry {uid: 'porteur'}) RETURN e.legal_name, e.legal_form")
    return tuple(rows[0])


@pytest.mark.parametrize("role", ["administrator", "superuser"])
async def test_an_administrator_or_a_superuser_sets_the_legal_name_and_form(graph, role):
    entry = await patch_entry("porteur", APSYTUDE, role)
    assert (entry.legal_name, entry.legal_form) == ("APSYTUDE", "5458")
    assert await stored(graph) == ("APSYTUDE", "5458")


@pytest.mark.parametrize("role", ["staff", "registered", None])
async def test_nobody_else_may_and_nothing_is_written(graph, role):
    with pytest.raises(HTTPException) as refused:
        await patch_entry("porteur", APSYTUDE, role)
    assert refused.value.status_code == 403
    assert await stored(graph) == (None, None)


async def test_null_removes_each_and_silence_keeps_them(graph):
    await patch_entry("porteur", APSYTUDE, "administrator")
    kept = await patch_entry("porteur", {"active": True}, "staff")
    assert (kept.legal_name, kept.legal_form) == ("APSYTUDE", "5458")
    only_form = await patch_entry("porteur", {"legal_form": None}, "administrator")
    assert (only_form.legal_name, only_form.legal_form) == ("APSYTUDE", None)
    removed = await patch_entry("porteur", {"legal_name": None}, "administrator")
    assert removed.legal_name is None
    assert await stored(graph) == (None, None)


async def test_the_name_is_kept_as_the_register_spells_it_without_the_blanks_around(graph):
    entry = await patch_entry("porteur", {"legal_name": "  CENTRE HOSPITALIER LE VINATIER \n"}, "administrator")
    assert entry.legal_name == "CENTRE HOSPITALIER LE VINATIER"


async def test_a_blank_name_removes_it(graph):
    await patch_entry("porteur", {"legal_name": "APSYTUDE"}, "administrator")
    removed = await patch_entry("porteur", {"legal_name": "   "}, "administrator")
    assert removed.legal_name is None
    assert await stored(graph) == (None, None)


@pytest.mark.parametrize("form", ["SARL", "545", "54580", "54 58", "٥٤٥٨", "0001"])
def test_a_legal_form_is_a_four_digit_code_the_register_issued(form):
    with pytest.raises(ValidationError):
        EntryPatch(legal_form=form)


def test_a_legal_form_with_spaces_around_is_still_its_code():
    assert EntryPatch(legal_form=" 5458 ").legal_form == "5458"


async def test_a_service_page_names_the_legal_unit_of_its_porteur(graph):
    await patch_entry("porteur", APSYTUDE, "administrator")
    await graph.cypher_query(
        """
        MATCH (p:Entry {uid: 'porteur'}), (s:Entry {uid: 'service'})
        CREATE (p)-[:HAS_EFFECTOR]->(:Effector {uid: 'e1', name_fr: 'Association de Psychologues pour les éTudes'})
        CREATE (s)-[:HAS_EFFECTOR]->(:Effector {uid: 'e2', name_fr: 'Happsy Line'})
        """
    )
    page = {}
    await add_entries_around(page, "service", "anonymous")
    assert (page["run_by"]["legal_name"], page["run_by"]["legal_form"]) == ("APSYTUDE", "5458")
