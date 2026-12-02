"""Editing a facet of an entry, through the entries API.

The directory's list of entries is cached (`v2:entries`) and carries the facets, so
a facet edited in the app must clear that cache: otherwise visitors keep reading the
old value until it expires. `free` and `anonymous_care` are three-valued: true, false,
or null for unknown. Sent as null they are forgotten, left out they are kept.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.serializers.entries import update_entry
from api.types.entry import EntryPatch

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def graph(neo4j_graph):
    await neo4j_graph.cypher_query("CREATE (:Entry {uid: 'mda', active: true, access: 'anonymous'})")
    return neo4j_graph


async def patch_entry(body, cleared):
    with (
        patch("api.serializers.entries.get_neo4j_role", AsyncMock(return_value="staff")),
        patch("api.serializers.entries.get_site_from_request", AsyncMock(return_value=SimpleNamespace())),
        patch("api.serializers.entries.clear_cache", cleared),
    ):
        return await update_entry("mda", EntryPatch(**body), SimpleNamespace(), {"sub": "someone"})


async def stored(adb, facet):
    rows, _ = await adb.cypher_query(f"MATCH (e:Entry {{uid: 'mda'}}) RETURN e.{facet}")
    return rows[0][0]


@pytest.mark.parametrize(
    "body",
    [{"free": True}, {"free": False}, {"free": None}, {"anonymous_care": True}, {"age_min": 11, "age_max": 21}],
)
async def test_a_facet_edit_clears_the_cached_list_of_entries(graph, body):
    cleared = AsyncMock()
    await patch_entry(body, cleared)
    assert [call.args[0] for call in cleared.await_args_list] == ["v2:entries"]


@pytest.mark.parametrize("facet", ["free", "anonymous_care"])
@pytest.mark.parametrize("value", [True, False])
async def test_a_yes_or_a_no_is_stored_as_sent(graph, facet, value):
    entry = await patch_entry({facet: value}, AsyncMock())
    assert getattr(entry, facet) is value
    assert await stored(graph, facet) is value


@pytest.mark.parametrize("facet", ["free", "anonymous_care"])
async def test_null_forgets_the_facet_and_silence_keeps_it(graph, facet):
    await patch_entry({facet: True}, AsyncMock())
    kept = await patch_entry({"age_min": 11}, AsyncMock())
    assert getattr(kept, facet) is True
    forgotten = await patch_entry({facet: None}, AsyncMock())
    assert getattr(forgotten, facet) is None
    assert await stored(graph, facet) is None


async def test_one_facet_edit_leaves_the_other_alone(graph):
    await patch_entry({"free": True, "anonymous_care": True}, AsyncMock())
    entry = await patch_entry({"free": False}, AsyncMock())
    assert entry.free is False
    assert entry.anonymous_care is True
