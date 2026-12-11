"""The /api/v1/directory/ mount is gone, and stays gone.

The site's directory and its settings are served by FastAPI at
/api/v2/directory (tests/api/test_directory_v2.py), which every frontend page
and BDD step reads. /api/v1/directory/timestamps had no caller left.

The app stays: its models, and the serializers the full-entry payload
borrows (tags, conventions, third-party payers). Only the Django views, their
URL conf and the serializers that served nothing else are retired.
"""

import importlib.util

import pytest
from django.urls import resolve
from django.urls.exceptions import Resolver404

pytestmark = pytest.mark.no_db


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/directory/",
        "/api/v1/directory",
        "/api/v1/directory/timestamps",
    ],
)
def test_the_url_does_not_resolve(path):
    with pytest.raises(Resolver404):
        resolve(path)


@pytest.mark.parametrize("module", ["directory.urls", "directory.views"])
def test_the_module_that_served_it_is_removed(module):
    assert importlib.util.find_spec(module) is None


@pytest.mark.parametrize(
    "name",
    [
        "DirectorySerializer",
        "SettingSerializer",
        "InputFieldSerializer",
        "TimestampSerializer",
        "EffectorSerializer",
    ],
)
def test_the_serializers_only_it_used_are_removed(name):
    from directory import serializers

    assert not hasattr(serializers, name)


def test_what_the_full_entry_payload_borrows_remains():
    from directory.serializers import (
        ConventionSerializer,
        TagSerializer,
        ThirdPartyPayerSerializer,
        display_tag_name,
    )

    assert ConventionSerializer and TagSerializer and ThirdPartyPayerSerializer and display_tag_name
