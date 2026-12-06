"""A directory's title, on its Neo4j node (tests/api/test_directory_title.py)."""
from api.graph import read, write

TITLES = """
MATCH (d:Directory) WHERE d.name IN $names AND d.title IS NOT NULL
RETURN d.name AS name, d.title AS title
"""

SET_TITLE = """
MATCH (d:Directory {name: $name})
SET d.title = $title
"""


async def titles(names) -> dict[str, str]:
    """name -> title, for those that have one."""
    return {row["name"]: row["title"] for row in await read(TITLES, names=list(names))}


async def title_of(name: str) -> str | None:
    return (await titles([name])).get(name)


async def set_title(name: str, title: str | None) -> None:
    """None removes it: Neo4j drops a property set to null."""
    await write(SET_TITLE, name=name, title=title)
