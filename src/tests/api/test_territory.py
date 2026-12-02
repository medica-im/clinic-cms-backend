"""The département and the région an entry's commune lies in.

An address says "37300 Joué-lès-Tours". Nobody, and no search engine, reads
"Indre-et-Loire" in that: a question about a département can only be answered
from a page that names it. The commune's département and the département's
région are edges in the graph, not properties of the facility, so they are read
from it and served beside the address.
"""
import pytest

from directory.territory import territory_of

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def graph(neo4j_graph):
    await neo4j_graph.cypher_query(
        """
        CREATE (r:RegionOfFrance {uid: 'r-cvl', name: 'Centre-Val de Loire', code: '24'})
        CREATE (d:DepartmentOfFrance {uid: 'd-37', name: 'Indre-et-Loire', code: '37'})
        CREATE (d)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(r)
        CREATE (:Commune:AdministrativeTerritorialEntityOfFrance {uid: 'c-joue', name_fr: 'Joué-lès-Tours'})
            -[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(d)
        CREATE (lone:DepartmentOfFrance {uid: 'd-00', name: 'Sans région', code: '00'})
        CREATE (:Commune:AdministrativeTerritorialEntityOfFrance {uid: 'c-lone', name_fr: 'Isolée'})
            -[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(lone)
        CREATE (:Commune:AdministrativeTerritorialEntityOfFrance {uid: 'c-nowhere', name_fr: 'Nulle part'})
        """
    )
    return neo4j_graph


async def test_a_commune_lies_in_its_department_and_its_region(graph):
    assert await territory_of("c-joue") == {
        "department": {"code": "37", "name": "Indre-et-Loire"},
        "region": {"code": "24", "name": "Centre-Val de Loire"},
    }


async def test_a_department_with_no_region_still_answers(graph):
    assert await territory_of("c-lone") == {
        "department": {"code": "00", "name": "Sans région"},
        "region": None,
    }


async def test_a_commune_in_no_department_has_no_territory(graph):
    assert await territory_of("c-nowhere") == {"department": None, "region": None}


async def test_an_unknown_commune_has_no_territory(graph):
    assert await territory_of("nope") == {"department": None, "region": None}
