"""The facet selectors a directory's list offers, on its Neo4j node (tests/api/test_directory_facet_selectors.py)."""
from api.graph import read, write

# In the order a professional with a patient uses them; the frontend's ORDER (facetFilters.ts).
FACET_SELECTORS = ("age", "access", "care_levels", "audiences", "free", "anonymous")

SELECTORS = """
MATCH (d:Directory) WHERE d.name IN $names AND d.facet_selectors IS NOT NULL
RETURN d.name AS name, d.facet_selectors AS selectors
"""

SET_SELECTORS = """
MATCH (d:Directory {name: $name})
SET d.facet_selectors = $selectors
"""


async def facet_selectors(names) -> dict[str, list[str]]:
    """name -> the selectors it offers, for those that offer any."""
    return {row["name"]: row["selectors"] for row in await read(SELECTORS, names=list(names))}


async def facet_selectors_of(name: str) -> list[str]:
    return (await facet_selectors([name])).get(name, [])


async def set_facet_selectors(name: str, selectors) -> None:
    """Stored in the vocabulary's order, once each; none removes the property (Neo4j drops a property set to null)."""
    chosen = set(selectors)
    ordered = [s for s in FACET_SELECTORS if s in chosen]
    await write(SET_SELECTORS, name=name, selectors=ordered or None)
