"""A user's own picture and site name.

The picture a user keeps for themselves is for internal screens, apart from an entry's
public avatar; they may offer it to an entry they OWN, never one they only created. The
site name starts as the Google name and is theirs to change: it is the name a message
is signed with, so it is cleaned like any name a person types.
"""
import io
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

pytestmark = pytest.mark.asyncio

GOOGLE = "https://lh3.example/me.jpg"
SMALL = {"sm": "/media/u1-a.256.jpg", "lg": "/media/u1-a.512.jpg"}


def image(size=600) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), (1, 2, 3)).save(buffer, format="JPEG")
    return buffer.getvalue()


def upload(payload: bytes, content_type="image/jpeg"):
    return {"file": ("me.jpg", payload, content_type)}


@pytest.fixture
def me(patch_jwt):
    """Signed in as u1, whose Google photo is in the token, with nothing uploaded yet."""
    from messaging import inboxes

    state = {"uploaded": None, "original": None, "owner": True, "stored": []}

    async def uploaded(uid):
        return state["uploaded"]

    async def save(uid, contents, filename):
        state["uploaded"] = SMALL
        state["original"] = (contents, "u1-a.jpg")

    async def delete(uid):
        state["uploaded"] = None

    async def original(uid):
        return state["original"]

    async def is_owner(entry, uid):
        return state["owner"]

    async def store(*args, **kwargs):
        state["stored"].append(args)

    with (
        patch_jwt({"sub": "s1", "picture": GOOGLE}),
        patch("api.routers.me.get_neo4j_user", AsyncMock(return_value=type("U", (), {"uid": "u1"})())) as user,
        patch("api.routers.me.pictures.uploaded", uploaded),
        patch("api.routers.me.pictures.save_uploaded", save),
        patch("api.routers.me.pictures.delete_uploaded", delete),
        patch("api.routers.me.pictures.uploaded_original", original),
        patch("api.routers.me.user_profile.google_pictures", AsyncMock(return_value={})) as google,
        patch("api.routers.me.user_profile.rename", AsyncMock()) as rename,
        patch.object(inboxes, "is_owner", is_owner),
        patch("api.routers.me.store_entry_avatar", store),
        patch("api.routers.me.clear_cache", AsyncMock()) as clear,
    ):
        state.update(user=user, google=google, rename=rename, clear=clear)
        yield state


async def test_the_picture_is_the_uploaded_one_and_the_google_one(versioned_client, me):
    me["uploaded"] = SMALL

    response = await versioned_client.get("/api/v2/users/me/picture")

    assert response.json() == {"uploaded": SMALL, "google": GOOGLE}


async def test_the_google_photo_known_to_the_site_is_given_when_the_token_has_none(versioned_client, me, patch_jwt):
    me["google"].return_value = {"u1": "https://g/stored.jpg"}

    with patch_jwt({"sub": "s1"}):
        response = await versioned_client.get("/api/v2/users/me/picture")

    assert response.json() == {"uploaded": None, "google": "https://g/stored.jpg"}


async def test_someone_signed_out_has_no_picture(versioned_client):
    assert (await versioned_client.get("/api/v2/users/me/picture")).status_code == 401


async def test_an_uploaded_picture_is_kept_and_returned(versioned_client, me):
    response = await versioned_client.put("/api/v2/users/me/picture", files=upload(image()))

    assert response.status_code == 200
    assert response.json() == {"uploaded": SMALL, "google": GOOGLE}


@pytest.mark.parametrize(
    "files, reason",
    [
        (upload(image(), "image/gif"), "JPEG, PNG, or WebP"),
        (upload(image(300)), "500x500"),
        (upload(b"not an image"), "Invalid image"),
    ],
)
async def test_a_picture_that_does_not_meet_the_rules_is_refused_and_nothing_is_kept(versioned_client, me, files, reason):
    response = await versioned_client.put("/api/v2/users/me/picture", files=files)

    assert response.status_code == 400 and reason in response.json()["detail"]
    assert me["uploaded"] is None


async def test_the_picture_can_be_removed(versioned_client, me):
    me["uploaded"] = SMALL

    response = await versioned_client.delete("/api/v2/users/me/picture")

    assert response.status_code == 204 and me["uploaded"] is None


async def test_the_site_name_is_changed_and_cleaned(versioned_client, me):
    response = await versioned_client.patch("/api/v2/users/me", json={"name": "  Dr Marie‮  Durand \n"})

    assert response.status_code == 200 and response.json() == {"name": "Dr Marie Durand"}
    me["rename"].assert_awaited_once_with("u1", "Dr Marie Durand")


@pytest.mark.parametrize("name", ["", "   ‮ ", "x" * 101])
async def test_an_empty_or_too_long_name_is_a_422(versioned_client, me, name):
    response = await versioned_client.patch("/api/v2/users/me", json={"name": name})

    assert response.status_code == 422
    me["rename"].assert_not_awaited()


async def test_an_owner_uses_their_picture_for_their_entry(versioned_client, me):
    await versioned_client.put("/api/v2/users/me/picture", files=upload(image()))

    response = await versioned_client.post("/api/v2/entries/e1/avatar/from-my-picture")

    assert response.status_code == 200
    ((uid, contents, filename, content_type), *rest) = me["stored"]
    assert (uid, contents, filename) == ("e1", me["original"][0], "u1-a.jpg") and not rest
    me["clear"].assert_awaited_once()


async def test_a_creator_who_does_not_own_the_entry_cannot_(versioned_client, me):
    await versioned_client.put("/api/v2/users/me/picture", files=upload(image()))
    me["owner"] = False

    response = await versioned_client.post("/api/v2/entries/e1/avatar/from-my-picture")

    assert response.status_code == 403 and me["stored"] == []


async def test_without_an_uploaded_picture_there_is_nothing_to_use(versioned_client, me):
    response = await versioned_client.post("/api/v2/entries/e1/avatar/from-my-picture")

    assert response.status_code == 409 and me["stored"] == []
