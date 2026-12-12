"""The site's messaging settings, and what the contact page is told.

Administrators and superusers of the site read and change the settings and
pick who reads the contact inbox. The contact page learns only whether it may
show a form to this visitor, and the inbox to post to when it may.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from messaging import inboxes, store
from messaging.inboxes import Inbox, Member, Reader, SiteSettings

pytestmark = pytest.mark.asyncio

SITE_INBOX = Inbox(uid="i1", kind="site", enabled=True, audience="public", org_uid="org")


@pytest.fixture
def site():
    """An organization `org`; the caller's role is set per test."""
    with (
        patch("api.routers.site_settings.caller_role", AsyncMock(return_value="administrator")) as role,
        patch("api.routers.site_settings.org_uid", AsyncMock(return_value="org")),
        patch.object(inboxes, "site_settings", AsyncMock(return_value=SiteSettings())),
        patch.object(inboxes, "update_site_settings", AsyncMock(return_value=SiteSettings())) as update,
        patch.object(inboxes, "site_inbox", AsyncMock(return_value=SITE_INBOX)),
        patch.object(inboxes, "find_site_inbox", AsyncMock(return_value=SITE_INBOX)) as find,
        patch.object(inboxes, "update_inbox", AsyncMock(return_value=SITE_INBOX)) as update_inbox,
        patch.object(inboxes, "readers", AsyncMock(return_value=[])),
        patch.object(inboxes, "set_site_inbox_readers", AsyncMock(return_value=[])) as set_readers,
        patch.object(inboxes, "members", AsyncMock(return_value=[Member(uid="u1", email="a@b.fr", name="A")])),
    ):
        yield {"role": role, "update": update, "find": find, "update_inbox": update_inbox, "set_readers": set_readers}


CALLS = [
    ("get", "/api/v2/site-settings", None),
    ("patch", "/api/v2/site-settings", {"entry_forms": True}),
    ("get", "/api/v2/site-members?q=a", None),
]


@pytest.mark.parametrize("role", [None, "registered", "staff"])
@pytest.mark.parametrize("method, url, body", CALLS)
async def test_only_administrators_and_superusers_manage_them(versioned_client, site, role, method, url, body):
    site["role"].return_value = role

    assert (await versioned_client.request(method.upper(), url, json=body)).status_code == 403


@pytest.mark.parametrize("role", ["administrator", "superuser"])
async def test_they_read_the_settings_with_the_contact_inbox_and_its_readers(versioned_client, site, role):
    site["role"].return_value = role

    response = await versioned_client.get("/api/v2/site-settings")

    assert response.status_code == 200
    assert response.json() == {
        "settings": SiteSettings().model_dump(),
        "contact_inbox": SITE_INBOX.model_dump(),
        "readers": [],
    }


@pytest.mark.parametrize("role", [None, "registered", "staff"])
async def test_the_message_metadata_is_for_administrators_and_superusers_only(versioned_client, site, role):
    site["role"].return_value = role

    assert (await versioned_client.get("/api/v2/site-messages")).status_code == 403


@pytest.mark.parametrize("role", ["administrator", "superuser"])
async def test_they_read_the_metadata_of_the_organizations_messages_never_their_content(versioned_client, site, role):
    site["role"].return_value = role
    row = store.Metadata(
        uid=uuid.uuid4(),
        inbox_uid="i1",
        origin_kind="site",
        origin={"site": "msp.example"},
        status="new",
        quarantine_reason=None,
        signed_in=False,
        sender_role=None,
        link_count=0,
        created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
    )
    with patch.object(store, "metadata", AsyncMock(return_value=[row])) as metadata:
        response = await versioned_client.get("/api/v2/site-messages")

    metadata.assert_awaited_once_with("org")
    assert response.status_code == 200
    (item,) = response.json()
    assert not {"body", "sender_name", "sender_email", "sender_phone", "links"} & set(item)


async def test_a_change_touches_only_what_it_names(versioned_client, site):
    await versioned_client.patch("/api/v2/site-settings", json={"retention_months": 6})

    site["update"].assert_awaited_once_with("org", retention_months=6)
    site["update_inbox"].assert_not_awaited()
    site["set_readers"].assert_not_awaited()


async def test_the_contact_inbox_is_opened_and_its_readers_picked(versioned_client, site):
    await versioned_client.patch(
        "/api/v2/site-settings",
        json={"contact_enabled": True, "contact_audience": "staff", "contact_readers": ["u1", "u2"]},
    )

    site["update_inbox"].assert_awaited_once_with("i1", enabled=True, audience="staff")
    site["set_readers"].assert_awaited_once_with("org", ["u1", "u2"])
    site["update"].assert_not_awaited()


@pytest.mark.parametrize("months", [0, 61])
async def test_a_retention_outside_one_month_to_five_years_is_a_422(versioned_client, site, months):
    response = await versioned_client.patch("/api/v2/site-settings", json={"retention_months": months})

    assert response.status_code == 422


async def test_the_picker_searches_the_members(versioned_client, site):
    response = await versioned_client.get("/api/v2/site-members?q=a")

    assert response.json() == [{"uid": "u1", "email": "a@b.fr", "name": "A"}]


@pytest.mark.parametrize(
    "inbox, role, expected",
    [
        (None, None, {"uid": None, "open": False, "retention_months": None}),
        (SITE_INBOX.model_copy(update={"enabled": False}), None, {"uid": None, "open": False, "retention_months": None}),
        (SITE_INBOX, None, {"uid": "i1", "open": True, "retention_months": 12}),
        (SITE_INBOX.model_copy(update={"audience": "staff"}), None, {"uid": None, "open": False, "retention_months": None}),
        (SITE_INBOX.model_copy(update={"audience": "staff"}), "staff", {"uid": "i1", "open": True, "retention_months": 12}),
    ],
)
async def test_the_contact_page_learns_whether_to_show_the_form(versioned_client, site, inbox, role, expected):
    site["find"].return_value = inbox
    site["role"].return_value = role

    assert (await versioned_client.get("/api/v2/contact-inbox")).json() == expected


async def test_the_contact_form_is_never_offered_to_administrators_only(versioned_client, site):
    response = await versioned_client.patch("/api/v2/site-settings", json={"contact_audience": "administrator"})

    assert response.status_code == 422
    site["update_inbox"].assert_not_awaited()


@pytest.mark.parametrize("audience", ["public", "staff"])
async def test_the_contact_form_may_be_open_to_everyone_or_to_the_team(versioned_client, site, audience):
    response = await versioned_client.patch("/api/v2/site-settings", json={"contact_audience": audience})

    assert response.status_code == 200
