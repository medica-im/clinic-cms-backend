"""The picture shown for a user: the one they uploaded, else their Google photo, else none.

Screens that list members ask for several at once, and must not need to know which of the
two sources each user has. The Google photo has one size, so both sizes are that address.
"""
import io

import pytest
from PIL import Image

from accounts import pictures
from api.user_profile import pictures_for

pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (600, 600), (7, 7, 7)).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture
async def users(neo4j_graph):
    await neo4j_graph.cypher_query(
        """
        CREATE (:User {uid: 'both', googlePicture: 'https://g/both.jpg'})
        CREATE (:User {uid: 'google', googlePicture: 'https://g/google.jpg'})
        CREATE (:User {uid: 'upload'})
        CREATE (:User {uid: 'none'})
        """
    )
    await pictures.save_uploaded("both", jpeg(), "me.jpg")
    await pictures.save_uploaded("upload", jpeg(), "me.jpg")


async def test_the_uploaded_picture_wins_then_the_google_one_then_none(users):
    found = await pictures_for(["both", "google", "upload", "none"])

    assert set(found) == {"both", "google", "upload"}
    assert "both-" in found["both"]["sm"] and found["both"]["sm"] != "https://g/both.jpg"
    assert found["google"] == {"sm": "https://g/google.jpg", "lg": "https://g/google.jpg"}
    assert "upload-" in found["upload"]["lg"]


async def test_nobody_in_the_list_is_an_empty_answer(users):
    assert await pictures_for([]) == {}
