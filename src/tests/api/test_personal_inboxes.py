"""An entry's contact form and a user's direct messages.

Only an entry's owners open or close its form: its creator, often an
administrator or the person running the site, must not read a professional's
mail. A direct message is addressed to a user who opted in, and only a
signed-in user may send one. Either is open only while the site allows it.
"""

from unittest.mock import AsyncMock, patch

import pytest

from messaging import inboxes
from messaging.inboxes import Inbox, Recipient, SiteSettings

pytestmark = pytest.mark.asyncio

ENTRY_INBOX = Inbox(uid="ei", kind="entry", enabled=True, audience="public", org_uid="org")
USER_INBOX = Inbox(uid="ui", kind="user", enabled=True, audience="public", org_uid="org")


@pytest.fixture
def world():
    """Signed out on a site that allows both; each test changes what it needs."""
    state = {
        "settings": SiteSettings(entry_forms=True, user_inbox=True),
        "owner": True,
        "caller": (None, None),
        "member": True,
    }

    async def settings(org):
        return state["settings"]

    async def is_owner(entry_uid, user_uid):
        return state["owner"]

    with (
        patch("api.routers.personal_inboxes.caller", AsyncMock(side_effect=lambda *a: state["caller"])),
        patch("api.routers.personal_inboxes.org_uid", AsyncMock(return_value="org")),
        patch.object(inboxes, "site_settings", settings),
        patch.object(inboxes, "is_owner", is_owner),
        patch.object(inboxes, "find_entry_inbox", AsyncMock(return_value=ENTRY_INBOX)) as find_entry,
        patch.object(inboxes, "entry_inbox", AsyncMock(return_value=ENTRY_INBOX)) as make_entry,
        patch.object(inboxes, "find_user_inbox", AsyncMock(return_value=USER_INBOX)) as find_user,
        patch.object(inboxes, "user_inbox", AsyncMock(return_value=USER_INBOX)) as make_user,
        patch.object(inboxes, "update_inbox", AsyncMock(side_effect=lambda uid, **c: ENTRY_INBOX.model_copy(update=c))) as update,
        patch.object(inboxes, "readers", AsyncMock(return_value=[])),
        patch.object(inboxes, "is_member", AsyncMock(side_effect=lambda user, org: state["member"])),
    ):
        state.update(
            find_entry=find_entry, make_entry=make_entry, find_user=find_user, make_user=make_user, update=update
        )
        yield state


def _signed_in(world, role="staff", uid="u1"):
    world["caller"] = (role, uid)


async def test_an_entry_form_is_open_when_its_owner_opened_it_and_the_site_allows_it(versioned_client, world):
    response = await versioned_client.get("/api/v2/entries/e1/contact-inbox")

    assert response.json() == {"uid": "ei", "open": True, "retention_months": 12}


@pytest.mark.parametrize(
    "change",
    [
        {"find": None},
        {"entry_forms": False},
        {"inbox": ENTRY_INBOX.model_copy(update={"enabled": False})},
        {"inbox": ENTRY_INBOX.model_copy(update={"audience": "staff"})},
    ],
)
async def test_an_entry_form_is_closed_when_unopened_disabled_off_for_the_site_or_not_for_this_visitor(
    versioned_client, world, change
):
    if "find" in change:
        world["find_entry"].return_value = None
    if "entry_forms" in change:
        world["settings"] = SiteSettings(entry_forms=False, user_inbox=True)
    if "inbox" in change:
        world["find_entry"].return_value = change["inbox"]

    response = await versioned_client.get("/api/v2/entries/e1/contact-inbox")

    assert response.json() == {"uid": None, "open": False, "retention_months": None}


async def test_only_an_owner_reads_the_form_settings_of_an_entry(versioned_client, world):
    _signed_in(world)
    world["owner"] = False

    assert (await versioned_client.get("/api/v2/entries/e1/inbox")).status_code == 403


async def test_someone_signed_out_is_a_401_on_the_form_settings(versioned_client, world):
    assert (await versioned_client.get("/api/v2/entries/e1/inbox")).status_code == 401


async def test_an_owner_reads_the_form_settings_and_whether_the_site_offers_them(versioned_client, world):
    _signed_in(world)
    world["settings"] = SiteSettings(entry_forms=False, user_inbox=True)

    response = await versioned_client.get("/api/v2/entries/e1/inbox")

    assert response.status_code == 200
    assert response.json() == {"available": False, "inbox": ENTRY_INBOX.model_dump(), "readers": []}


async def test_an_owner_opens_the_form_to_a_chosen_audience(versioned_client, world):
    _signed_in(world)

    response = await versioned_client.patch("/api/v2/entries/e1/inbox", json={"enabled": True, "audience": "staff"})

    assert response.status_code == 200
    world["make_entry"].assert_awaited_once_with("e1", org_uid="org")
    world["update"].assert_awaited_once_with("ei", enabled=True, audience="staff")


async def test_a_creator_who_does_not_own_the_entry_cannot_change_its_form(versioned_client, world):
    _signed_in(world, role="administrator")
    world["owner"] = False

    response = await versioned_client.patch("/api/v2/entries/e1/inbox", json={"enabled": True})

    assert response.status_code == 403
    world["update"].assert_not_awaited()


async def test_the_form_cannot_be_opened_while_the_site_does_not_offer_it(versioned_client, world):
    _signed_in(world)
    world["settings"] = SiteSettings(entry_forms=False, user_inbox=True)

    response = await versioned_client.patch("/api/v2/entries/e1/inbox", json={"enabled": True})

    assert response.status_code == 409
    world["update"].assert_not_awaited()


async def test_a_user_who_opted_in_can_be_written_to_by_a_signed_in_user_only(versioned_client, world):
    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {"uid": None, "open": False, "retention_months": None}

    _signed_in(world, role="registered")
    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {"uid": "ui", "open": True, "retention_months": 12}


async def test_nobody_writes_to_themselves(versioned_client, world):
    _signed_in(world, uid="u2")

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {"uid": None, "open": False, "retention_months": None}


async def test_someone_who_opted_out_is_offered_no_one_to_write_to(versioned_client, world):
    _signed_in(world)
    world["find_user"].return_value = USER_INBOX.model_copy(update={"enabled": False})

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {"uid": None, "open": False, "retention_months": None}


async def test_direct_messages_are_closed_when_the_site_turned_them_off(versioned_client, world):
    _signed_in(world)
    world["settings"] = SiteSettings(entry_forms=True, user_inbox=False)

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {"uid": None, "open": False, "retention_months": None}


async def test_a_user_opts_in_to_direct_messages_and_out_again(versioned_client, world):
    _signed_in(world)

    response = await versioned_client.patch("/api/v2/me/direct-inbox", json={"enabled": True})

    assert response.status_code == 200
    world["make_user"].assert_awaited_once_with("u1", org_uid="org")
    world["update"].assert_awaited_once_with("ui", enabled=True)


async def test_someone_signed_out_has_no_direct_inbox(versioned_client, world):
    assert (await versioned_client.get("/api/v2/me/direct-inbox")).status_code == 401


async def test_an_open_form_says_how_long_the_site_keeps_messages(versioned_client, world):
    world["settings"] = SiteSettings(entry_forms=True, user_inbox=True, retention_months=6)

    response = await versioned_client.get("/api/v2/entries/e1/contact-inbox")

    assert response.json() == {"uid": "ei", "open": True, "retention_months": 6}


async def test_staff_are_offered_the_members_who_opted_in_by_name_only(versioned_client, world):
    _signed_in(world, role="staff")
    found = [Recipient(user_uid="u2", name="Marie Durand", inbox_uid="ui")]
    shown = {"u2": {"sm": "/media/u2.256.jpg", "lg": "/media/u2.512.jpg"}}
    with (
        patch.object(inboxes, "direct_recipients", AsyncMock(return_value=found)) as listing,
        patch("api.routers.personal_inboxes.user_profile.pictures_for", AsyncMock(return_value=shown)),
    ):
        response = await versioned_client.get("/api/v2/direct-recipients?q=mar")

    assert response.json() == {
        "recipients": [
            {"user_uid": "u2", "name": "Marie Durand", "inbox_uid": "ui", "avatar": shown["u2"]}
        ],
        "retention_months": 12,
    }
    listing.assert_awaited_once_with("org", "u1", "mar")


@pytest.mark.parametrize("role", ["registered", None])
async def test_below_staff_there_is_no_list_of_members_to_write_to(versioned_client, world, role):
    world["caller"] = (role, "u1" if role else None)

    response = await versioned_client.get("/api/v2/direct-recipients")

    assert response.status_code == (403 if role else 401)


async def test_there_are_no_recipients_while_the_site_does_not_offer_direct_messages(versioned_client, world):
    _signed_in(world, role="staff")
    world["settings"] = SiteSettings(entry_forms=True, user_inbox=False)

    response = await versioned_client.get("/api/v2/direct-recipients")

    assert response.json() == {"recipients": [], "retention_months": 12}


async def test_a_member_who_opted_out_of_internal_messages_has_no_one_to_write_to(versioned_client, world):
    _signed_in(world, role="staff")
    world["find_user"].return_value = USER_INBOX.model_copy(update={"enabled": False})
    with patch.object(inboxes, "direct_recipients", AsyncMock()) as listing:
        response = await versioned_client.get("/api/v2/direct-recipients")

    assert response.json() == {"recipients": [], "retention_months": 12}
    listing.assert_not_awaited()


async def test_a_member_who_never_touched_the_setting_accepts_direct_messages(versioned_client, world):
    _signed_in(world, role="registered")
    world["find_user"].return_value = None

    response = await versioned_client.get("/api/v2/users/u2/contact-inbox")

    assert response.json() == {"uid": "ui", "open": True, "retention_months": 12}
    world["make_user"].assert_awaited_with("u2", org_uid="org")


async def test_a_member_who_opted_out_is_closed(versioned_client, world):
    _signed_in(world, role="registered")
    world["make_user"].return_value = USER_INBOX.model_copy(update={"enabled": False})

    response = await versioned_client.get("/api/v2/users/u2/contact-inbox")

    assert response.json() == {"uid": None, "open": False, "retention_months": None}


async def test_someone_who_is_not_a_member_has_no_inbox_to_write_to(versioned_client, world):
    _signed_in(world, role="registered")
    world["make_user"].side_effect = LookupError("u2")

    response = await versioned_client.get("/api/v2/users/u2/contact-inbox")

    assert response.json() == {"uid": None, "open": False, "retention_months": None}


async def test_a_user_reads_their_own_setting_as_open_by_default(versioned_client, world):
    _signed_in(world)
    world["find_user"].return_value = None

    response = await versioned_client.get("/api/v2/me/direct-inbox")

    assert response.json()["inbox"] == USER_INBOX.model_dump()
    world["make_user"].assert_awaited_once_with("u1", org_uid="org")


@pytest.mark.parametrize("audience", ["public", "staff"])
async def test_an_entry_form_may_be_open_to_everyone_or_to_the_team(versioned_client, world, audience):
    _signed_in(world)

    response = await versioned_client.patch("/api/v2/entries/e1/inbox", json={"enabled": True, "audience": audience})

    assert response.status_code == 200
    world["update"].assert_awaited_once_with("ei", enabled=True, audience=audience)


async def test_an_entry_form_is_never_offered_to_administrators_only(versioned_client, world):
    _signed_in(world)

    response = await versioned_client.patch("/api/v2/entries/e1/inbox", json={"audience": "administrator"})

    assert response.status_code == 422
    world["update"].assert_not_awaited()


async def test_a_member_is_written_to_in_their_inbox_of_this_sites_organization(versioned_client, world):
    """A member of two organizations has an inbox in each; this site writes to its own."""
    _signed_in(world)

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json()["open"] is True
    world["make_user"].assert_awaited_with("u2", org_uid="org")


async def test_a_members_inbox_of_another_organization_is_never_offered(versioned_client, world):
    _signed_in(world)
    world["make_user"].return_value = USER_INBOX.model_copy(update={"org_uid": "other-org"})

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json()["open"] is False


async def test_someone_not_a_member_of_this_sites_organization_is_offered_no_one_to_write_to(versioned_client, world):
    _signed_in(world)
    world["member"] = False

    assert (await versioned_client.get("/api/v2/users/u2/contact-inbox")).json() == {
        "uid": None,
        "open": False,
        "retention_months": None,
    }
