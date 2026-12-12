"""A picture a user keeps for themselves, for the screens that list members.

One per user, replaced rather than added to: the previous file and its thumbnails go,
so the disk holds exactly what is shown. The address changes with every upload, so a
browser never keeps showing the old face. A user without one has none, and asking for
the pictures of several users answers only for those who have one.
"""
import io
import os

import pytest
from PIL import Image

from accounts import pictures
from accounts.models import UserPicture

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]


def jpeg(color=(200, 50, 50), size=(600, 600)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


def files(root) -> list[str]:
    return sorted(p for _, _, names in os.walk(root) for p in names)


async def test_a_user_has_no_picture_until_they_upload_one():
    assert await pictures.uploaded("u1") is None
    assert await pictures.uploaded_for(["u1", "u2"]) == {}


async def test_an_uploaded_picture_comes_back_as_two_sizes():
    await pictures.save_uploaded("u1", jpeg(), "me.jpg")

    found = await pictures.uploaded("u1")

    assert set(found) == {"sm", "lg"}
    assert all(url.startswith("/media/") and "u1-" in url for url in found.values())


async def test_replacing_it_keeps_exactly_one_picture_on_disk_under_a_new_address(media):
    await pictures.save_uploaded("u1", jpeg(), "me.jpg")
    before = await pictures.uploaded("u1")
    files_before = files(media)

    await pictures.save_uploaded("u1", jpeg((10, 200, 10)), "me.jpg")

    after = await pictures.uploaded("u1")
    assert after["sm"] != before["sm"]
    assert await UserPicture.objects.filter(user_uid="u1").acount() == 1
    assert len(files(media)) == len(files_before)
    assert not set(files_before) & set(files(media))


async def test_removing_it_deletes_the_files_and_the_row(media):
    await pictures.save_uploaded("u1", jpeg(), "me.jpg")

    await pictures.delete_uploaded("u1")

    assert await pictures.uploaded("u1") is None
    assert files(media) == []


async def test_removing_a_picture_that_does_not_exist_is_not_an_error():
    await pictures.delete_uploaded("nobody")


async def test_the_pictures_of_several_users_answer_only_for_those_who_have_one():
    await pictures.save_uploaded("u1", jpeg(), "me.jpg")
    await pictures.save_uploaded("u3", jpeg(), "me.jpg")

    found = await pictures.uploaded_for(["u1", "u2", "u3"])

    assert set(found) == {"u1", "u3"}
    assert set(found["u1"]) == {"sm", "lg"}


async def test_the_original_file_comes_back_for_reuse_elsewhere():
    original = jpeg((9, 99, 199))
    await pictures.save_uploaded("u1", original, "me.jpg")

    contents, filename = await pictures.uploaded_original("u1")

    assert contents == original
    assert filename.endswith(".jpg")


async def test_a_user_without_a_picture_has_no_original():
    assert await pictures.uploaded_original("u1") is None
