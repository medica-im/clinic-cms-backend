"""The rules a picture must meet, for an entry's avatar and a user's own picture alike.

A picture is JPEG, PNG or WebP, at most 5 MB, at least 500 x 500 pixels: smaller is
blurred at 512, and a file that is not an image must be refused before anything is
stored. Each refusal is a 400 with its reason, so the uploader can say what to fix.
"""
import io

import pytest
from fastapi import HTTPException
from PIL import Image

from api.images import MAX_FILE_SIZE, check_image, check_type, stored_name

pytestmark = pytest.mark.no_db


def png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def refusal(call, *args) -> HTTPException:
    with pytest.raises(HTTPException) as error:
        call(*args)
    assert error.value.status_code == 400
    return error.value


@pytest.mark.parametrize("content_type", ["image/jpeg", "image/png", "image/webp"])
def test_the_three_formats_are_accepted(content_type):
    check_type(content_type)


@pytest.mark.parametrize("content_type", ["image/gif", "application/pdf", "text/html", None])
def test_any_other_type_is_refused(content_type):
    assert "JPEG, PNG, or WebP" in refusal(check_type, content_type).detail


def test_a_picture_of_500_pixels_is_accepted():
    check_image(png(500, 500))


def test_a_smaller_one_is_refused_with_the_minimum():
    assert "500x500" in refusal(check_image, png(499, 800)).detail


def test_a_file_that_is_not_an_image_is_refused():
    assert "Invalid image" in refusal(check_image, b"not an image").detail


def test_a_file_over_5_mb_is_refused():
    assert "too large" in refusal(check_image, b"0" * (MAX_FILE_SIZE + 1)).detail


@pytest.mark.parametrize("filename, extension", [("me.PNG", "png"), ("me.jpeg", "jpeg"), ("me.gif", "jpg"), (None, "jpg")])
def test_the_stored_name_keeps_the_uid_a_distinct_suffix_and_a_known_extension(filename, extension):
    first, second = stored_name("u1", filename), stored_name("u1", filename)

    assert first.startswith("u1-") and first.endswith(f".{extension}")
    assert first != second
