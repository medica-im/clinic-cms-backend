"""The address of a full entry names its département and its région.

See test_territory.py for why. This pins that the entry lookup serves them
beside the street and the city, on an entry built the way the application
builds one.
"""
import pytest
from neomodel import adb

from directory.utils import async_find_entry

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ENTRY = "e" * 32


@pytest.fixture
async def entry(neo4j_graph):
    await adb.cypher_query(
        """
        CREATE (country:Country {uid: $country, name: 'France'})
        CREATE (region:RegionOfFrance {uid: $region, name: 'Centre-Val de Loire', code: '24'})
        CREATE (dpt:DepartmentOfFrance {uid: $dpt, name: 'Indre-et-Loire', code: '37'})
        CREATE (c:AdministrativeTerritorialEntityOfFrance:Commune {uid: $commune, name_fr: 'Joué-lès-Tours'})
        CREATE (f:Facility {uid: $facility, slug: 'cabinet-victor-hugo', name: 'Cabinet Victor Hugo', zip: '37300'})
        CREATE (et:EffectorType:HCW {uid: $type, name_fr: 'infirmier en pratique avancée', label_fr: 'IPA',
                                     synonyms_fr: [], definition_fr: '', slug_fr: 'ipa'})
        CREATE (e:Effector {uid: $effector, name_fr: 'Laurent Salsac'})
        CREATE (entry:Entry {uid: $entry, slug: 'salsac-laurent-ipa-37', active: true})
        CREATE (f)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(c)
        CREATE (c)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(dpt)
        CREATE (dpt)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(region)
        CREATE (region)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(country)
        CREATE (entry)-[:HAS_FACILITY]->(f), (entry)-[:HAS_EFFECTOR]->(e), (entry)-[:HAS_EFFECTOR_TYPE]->(et)
        CREATE (:Directory {name: 'unipa'})-[:HAS_ENTRY]->(entry)
        """,
        {"country": "1" * 32, "region": "2" * 32, "dpt": "3" * 32, "commune": "4" * 32,
         "facility": "5" * 32, "type": "6" * 32, "effector": "7" * 32, "entry": ENTRY},
    )


async def test_the_address_names_the_department_and_the_region(entry):
    found = await async_find_entry(uid=ENTRY)

    assert found["address"]["department"] == {"code": "37", "name": "Indre-et-Loire"}
    assert found["address"]["region"] == {"code": "24", "name": "Centre-Val de Loire"}


async def test_the_rest_of_the_address_is_unchanged(entry):
    found = await async_find_entry(uid=ENTRY)

    assert found["address"]["city"] == "Joué-lès-Tours"
    assert found["address"]["zip"] == "37300"
