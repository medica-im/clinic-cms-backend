"""The schema.org type of an organization of this type: Pharmacy, Hospital, MedicalClinic…

A machine reading an entry's page must be told what it is: a pharmacy is not "an
organization", and a search engine or a chat bot answering "find a pharmacy in
Tours" relies on it. Only the people who know the types can say which schema.org
type fits each, so it is written by the console with the rest of the type, from
a closed list. A profession is a person and needs none; a type from before it has
none, which reads as a plain Organization, not as a guess.
"""
import pytest
from asgiref.sync import sync_to_async
from pydantic import ValidationError

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def post(**overrides):
    from api.types.effector_type import EffectorTypePost

    name = overrides.pop("name", "pharmacie")
    return EffectorTypePost(name_fr=name, label_fr=name, slug_fr=name, **overrides)


@pytest.mark.parametrize("schema_org", ["Pharmacy", "Hospital", "MedicalClinic", "NGO", "Organization"])
async def test_a_type_says_which_schema_org_type_it_is(neo4j_graph, schema_org):
    from api.serializers.effector_type import create_effector_type, get_effector_type

    created = await create_effector_type(post(name=schema_org.lower(), nature="service", schema_org=schema_org))

    assert created.schema_org == schema_org
    assert (await sync_to_async(get_effector_type)(uid=created.uid)).schema_org == schema_org


async def test_nothing_else_is_a_schema_org_type(neo4j_graph):
    with pytest.raises(ValidationError):
        post(schema_org="Person")
    with pytest.raises(ValidationError):
        post(schema_org="Pharmacie")


async def test_a_patch_changes_only_that(neo4j_graph):
    from api.serializers.effector_type import create_effector_type, update_effector_type
    from api.types.effector_type import EffectorTypePatch

    created = await create_effector_type(post(nature="service", schema_org="MedicalOrganization"))

    updated = await update_effector_type(created.uid, EffectorTypePatch(schema_org="Pharmacy"))

    assert updated.schema_org == "Pharmacy"
    assert updated.nature == "service"


async def test_a_type_from_before_the_property_has_none(neo4j_graph):
    from api.serializers.effector_type import get_effector_type

    await neo4j_graph.cypher_query(
        "CREATE (:EffectorType {uid: 'old0000000000000000000000000000c', name_fr: 'kiné', label_fr: 'kiné', slug_fr: 'kine'})"
    )

    assert (await sync_to_async(get_effector_type)(uid="old0000000000000000000000000000c")).schema_org is None


async def test_an_entry_of_the_type_carries_it(neo4j_graph):
    from neomodel import adb

    from directory.utils import async_find_entry
    from api.serializers.fullentry import createFullEntryResource

    await adb.cypher_query(
        """
        CREATE (country:Country {uid: $country, name: 'France'})
        CREATE (dpt:DepartmentOfFrance {uid: $dpt, name: 'Indre-et-Loire', code: '37'})
        CREATE (c:AdministrativeTerritorialEntityOfFrance:Commune {uid: $commune, name_fr: 'Tours'})
        CREATE (f:Facility {uid: $facility, slug: 'pharmacie-du-centre', name: 'Pharmacie du Centre'})
        CREATE (et:EffectorType {uid: $type, name_fr: 'pharmacie', label_fr: 'pharmacie', synonyms_fr: [],
                                 definition_fr: '', slug_fr: 'pharmacie', nature: 'service', schema_org: 'Pharmacy'})
        CREATE (e:Effector {uid: $effector, name_fr: 'Pharmacie du Centre'})
        CREATE (entry:Entry {uid: $entry, slug: 'pharmacie-du-centre-37', active: true})
        CREATE (f)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(c)
        CREATE (c)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(dpt)
        CREATE (dpt)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(country)
        CREATE (entry)-[:HAS_FACILITY]->(f), (entry)-[:HAS_EFFECTOR]->(e), (entry)-[:HAS_EFFECTOR_TYPE]->(et)
        CREATE (:Directory {name: 'unipa'})-[:HAS_ENTRY]->(entry)
        """,
        {"country": "1" * 32, "dpt": "2" * 32, "commune": "3" * 32, "facility": "4" * 32,
         "type": "5" * 32, "effector": "6" * 32, "entry": "7" * 32},
    )

    resource = await createFullEntryResource(await async_find_entry(uid="7" * 32))

    assert resource["effector_type"]["schema_org"] == "Pharmacy"
