"""Whether a directory shows « À corriger sur cette fiche », and to whom.

The box of what an entry is missing (GET /entries/{uid}/quality) follows a setting of the
entry's directory, kept on its Neo4j node beside `minimum_role`: off until someone turns it
on, then superusers only, administrators and up, or the entry's owner or creator and up.
Only a superuser changes it, while the rules behind the box are still being settled.
"""
import pytest

from tests.api.test_directory_lists_owner_entry import (  # noqa: F401
    DIRECTORY,
    SIBLING,
    django_directories,
    graph,
    mock_role,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def node_level(name: str):
    from neomodel import adb

    rows, _ = await adb.cypher_query("MATCH (d:Directory {name: $name}) RETURN d.quality_box", {"name": name})
    return rows[0][0]


async def listed(client) -> dict[str, dict]:
    response = await client.get("/directories")
    assert response.status_code == 200, response.text
    return {d["name"]: d for d in response.json()}


async def test_a_directory_shows_no_box_until_someone_turns_it_on(client, patch_jwt, jwt_superuser, django_directories):  # noqa: F811
    with patch_jwt(jwt_superuser), mock_role("superuser"):
        rows = await listed(client)

    assert rows[DIRECTORY]["quality_box"] == "off"


@pytest.mark.parametrize("level", ["superuser", "administrator", "owner", "off"])
async def test_a_superuser_sets_who_sees_it(client, patch_jwt, jwt_superuser, django_directories, level):  # noqa: F811
    with patch_jwt(jwt_superuser), mock_role("superuser"):
        response = await client.patch(f"/directories/{django_directories['sibling']}", json={"quality_box": level})

    assert response.status_code == 200, response.text
    assert response.json()["quality_box"] == level
    assert await node_level(SIBLING) == level


async def test_it_leaves_the_other_settings_alone(client, patch_jwt, jwt_superuser, django_directories):  # noqa: F811
    with patch_jwt(jwt_superuser), mock_role("superuser"):
        await client.patch(f"/directories/{django_directories['sibling']}", json={"minimum_role": "staff"})
        response = await client.patch(f"/directories/{django_directories['sibling']}", json={"quality_box": "owner"})

    assert response.json()["minimum_role"] == "staff"


async def test_an_administrator_may_not_change_it(client, patch_jwt, jwt_administrator, django_directories):  # noqa: F811
    with patch_jwt(jwt_administrator), mock_role("administrator"):
        response = await client.patch(f"/directories/{django_directories['sibling']}", json={"quality_box": "owner"})

    assert response.status_code == 403
    assert await node_level(SIBLING) is None


async def test_an_unknown_level_is_refused(client, patch_jwt, jwt_superuser, django_directories):  # noqa: F811
    with patch_jwt(jwt_superuser), mock_role("superuser"):
        response = await client.patch(f"/directories/{django_directories['sibling']}", json={"quality_box": "staff"})

    assert response.status_code == 422
