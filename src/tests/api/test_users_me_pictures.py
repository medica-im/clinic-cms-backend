"""/users/me carries the picture a user uploaded, and remembers their Google photo.

The Google photo is only in a sign-in token, which only that user's own requests carry.
Remembering its address on the user is what lets other screens show it. An uploaded
picture wins wherever a picture is shown, so the response says both and lets the
screen choose.
"""
import io

import pytest
from PIL import Image

from tests.api.test_suspended_identity import _seed, organization  # noqa: F401 - organization is a fixture

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

GOOGLE = "https://lh3.example/me.jpg"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (600, 600), (5, 5, 5)).save(buffer, format="JPEG")
    return buffer.getvalue()


async def test_the_google_photo_is_remembered_from_the_token_and_the_response_keeps_it(
    versioned_client, patch_jwt, jwt_staff, neo4j_graph, site, transactional_db
):
    user_uid = await _seed("staff", jwt_staff["sub"])

    with patch_jwt({**jwt_staff, "picture": GOOGLE}):
        response = await versioned_client.get("/api/v2/users/me")

    assert response.status_code == 200, response.text
    assert response.json()["picture"] == GOOGLE
    assert response.json()["uploaded_picture"] is None
    rows, _ = await neo4j_graph.cypher_query(
        "MATCH (u:User {uid: $uid}) RETURN u.googlePicture", {"uid": user_uid}
    )
    assert rows == [[GOOGLE]]


async def test_an_uploaded_picture_is_part_of_the_response(
    versioned_client, patch_jwt, jwt_staff, neo4j_graph, site, transactional_db
):
    from accounts import pictures

    user_uid = await _seed("staff", jwt_staff["sub"])
    await pictures.save_uploaded(user_uid, jpeg(), "me.jpg")

    with patch_jwt({**jwt_staff, "picture": GOOGLE}):
        response = await versioned_client.get("/api/v2/users/me")

    uploaded = response.json()["uploaded_picture"]
    assert set(uploaded) == {"sm", "lg"} and user_uid in uploaded["sm"]
