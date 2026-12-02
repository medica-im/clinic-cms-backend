"""The département and the région a commune lies in, served beside an entry's address.

A facility's address names a commune and a postcode; the département and the région are
edges further up the graph (Commune → DepartmentOfFrance → RegionOfFrance), not properties
of the facility. A page that says "Indre-et-Loire" can be found by someone asking for
Indre-et-Loire; one that says "37300" can not.
"""
from api.graph import read

_NOTHING = {"department": None, "region": None}


async def territory_of(commune_uid: str) -> dict:
    """`{"department": {code, name} | None, "region": {code, name} | None}` for the commune."""
    rows = await read(
        """
        MATCH (:Commune {uid: $uid})-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(d:DepartmentOfFrance)
        OPTIONAL MATCH (d)-[:LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY]->(r:RegionOfFrance)
        RETURN d.code AS department_code, d.name AS department_name,
               r.code AS region_code, r.name AS region_name
        LIMIT 1
        """,
        uid=commune_uid,
    )
    if not rows:
        return dict(_NOTHING)
    row = rows[0]
    return {
        "department": {"code": row["department_code"], "name": row["department_name"]},
        "region": (
            {"code": row["region_code"], "name": row["region_name"]}
            if row["region_name"] is not None
            else None
        ),
    }
