"""Reading an inbox: only its readers, whatever their role.

No role grants reading: an inbox is read by the users it names and nobody
else, so an administrator does not read a user's messages by being one. A
message is reached through its inbox, so the same rule covers changing,
deleting and flagging it.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from messaging import inboxes, store
from messaging.inboxes import Inbox, Reader
from messaging.intake import Refused
from messaging.store import Message

pytestmark = pytest.mark.asyncio

INBOX = Inbox(uid="i1", kind="site", enabled=True, audience="public", org_uid="org")
UID = uuid.uuid4()
MESSAGE = Message(
    uid=UID,
    inbox_uid="i1",
    org_uid="org",
    origin_kind="site",
    origin={"site": "msp.example"},
    sender_user_uid=None,
    sender_role=None,
    sender_name="Jean Dupont",
    sender_email="jean@example.org",
    sender_phone=None,
    body="Bonjour",
    links=[],
    status="new",
    quarantine_reason=None,
    created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
)


@pytest.fixture
def as_user():
    """Signed in as u1, who reads i1 unless a test says otherwise."""
    with (
        patch("api.routers.messages.caller", AsyncMock(return_value=("staff", "u1"))) as who,
        patch.object(inboxes, "readers", AsyncMock(return_value=[Reader(uid="u1", email=None, name=None, with_body=False)])) as readers,
        patch.object(store, "get", AsyncMock(return_value=MESSAGE)),
    ):
        yield {"caller": who, "readers": readers}


@pytest.fixture
def not_a_reader(as_user):
    as_user["readers"].return_value = [Reader(uid="someone-else", email=None, name=None, with_body=False)]
    return as_user


CALLS = [
    ("get", "/api/v2/messages?inbox=i1", None),
    ("patch", f"/api/v2/messages/{UID}", {"status": "read"}),
    ("delete", f"/api/v2/messages/{UID}", None),
    ("post", f"/api/v2/messages/{UID}/spam", None),
    ("get", "/api/v2/me/inboxes", None),
]


async def _call(client, method, url, body):
    return await client.request(method.upper(), url, json=body)


@pytest.mark.parametrize("method, url, body", CALLS)
async def test_someone_signed_out_is_a_401(versioned_client, as_user, method, url, body):
    as_user["caller"].return_value = (None, None)

    assert (await _call(versioned_client, method, url, body)).status_code == 401


@pytest.mark.parametrize("role", ["administrator", "superuser"])
@pytest.mark.parametrize("method, url, body", CALLS[:4])
async def test_no_role_reads_an_inbox_it_is_not_a_reader_of(versioned_client, not_a_reader, role, method, url, body):
    not_a_reader["caller"].return_value = (role, "u1")

    assert (await _call(versioned_client, method, url, body)).status_code == 403


@pytest.mark.parametrize("method, url, body", CALLS[1:4])
async def test_an_unknown_message_is_a_404(versioned_client, as_user, method, url, body):
    with patch.object(store, "get", AsyncMock(return_value=None)):
        assert (await _call(versioned_client, method, url, body)).status_code == 404


async def test_a_reader_lists_the_inbox(versioned_client, as_user):
    with patch.object(store, "listing", AsyncMock(return_value=[MESSAGE])) as listing:
        response = await versioned_client.get("/api/v2/messages?inbox=i1&quarantined=true")

    assert response.status_code == 200
    assert [m["uid"] for m in response.json()] == [str(UID)]
    listing.assert_awaited_once_with(["i1"], quarantined=True)


async def test_who_reads_is_decided_now_so_a_reader_added_later_reads_earlier_messages(versioned_client, not_a_reader):
    with patch.object(store, "listing", AsyncMock(return_value=[MESSAGE])):
        before = await versioned_client.get("/api/v2/messages?inbox=i1")
        not_a_reader["readers"].return_value = [Reader(uid="u1", email=None, name=None, with_body=False)]
        after = await versioned_client.get("/api/v2/messages?inbox=i1")

    assert before.status_code == 403
    assert [m["uid"] for m in after.json()] == [str(UID)]


async def test_a_reader_changes_the_status(versioned_client, as_user):
    with patch.object(store, "set_status", AsyncMock()) as set_status:
        response = await versioned_client.patch(f"/api/v2/messages/{UID}", json={"status": "answered"})

    assert response.status_code == 204
    set_status.assert_awaited_once_with(UID, "answered")


async def test_an_unknown_status_is_a_422(versioned_client, as_user):
    assert (await versioned_client.patch(f"/api/v2/messages/{UID}", json={"status": "gone"})).status_code == 422


async def test_a_reader_deletes(versioned_client, as_user):
    with patch.object(store, "delete", AsyncMock()) as delete:
        assert (await versioned_client.delete(f"/api/v2/messages/{UID}")).status_code == 204
    delete.assert_awaited_once_with(UID)


async def test_a_reader_flags_spam(versioned_client, as_user):
    with patch.object(store, "mark_spam", AsyncMock(return_value="i1")) as mark_spam:
        assert (await versioned_client.post(f"/api/v2/messages/{UID}/spam")).status_code == 204
    mark_spam.assert_awaited_once_with(UID)


async def test_a_user_sees_the_inboxes_they_read_with_unread_counts(versioned_client, as_user):
    with (
        patch.object(inboxes, "inboxes_read_by", AsyncMock(return_value=[INBOX])),
        patch.object(store, "unread_counts", AsyncMock(return_value={"i1": 3})),
    ):
        response = await versioned_client.get("/api/v2/me/inboxes")

    assert response.json() == [{"inbox": INBOX.model_dump(), "unread": 3, "with_body": False}]


async def test_a_reader_chooses_whether_notifications_carry_the_message(versioned_client, as_user):
    with patch.object(inboxes, "set_with_body", AsyncMock()) as set_with_body:
        response = await versioned_client.patch("/api/v2/me/inboxes/i1", json={"with_body": True})

    assert response.status_code == 204
    set_with_body.assert_awaited_once_with("i1", "u1", True)


async def test_that_choice_is_a_403_for_someone_who_does_not_read_it(versioned_client, as_user):
    with patch.object(inboxes, "set_with_body", AsyncMock(side_effect=LookupError)):
        assert (await versioned_client.patch("/api/v2/me/inboxes/i1", json={"with_body": True})).status_code == 403


@pytest.fixture
def reply():
    from api.routers.messages import Sender
    from messaging import intake

    who = Sender(role="staff", user_uid="u1", name="Marie Durand", site="msp.example")
    with (
        patch("api.routers.messages.sender", AsyncMock(return_value=who)),
        patch.object(intake, "reply", AsyncMock(return_value=uuid.uuid4())) as answer,
    ):
        yield answer


async def test_a_reader_answers_a_signed_in_sender_in_the_app(versioned_client, as_user, reply):
    response = await versioned_client.post(f"/api/v2/messages/{UID}/reply", json={"body": "Merci, voici la réponse."})

    assert response.status_code == 204
    reply.assert_awaited_once_with(
        UID, "Merci, voici la réponse.", reader_uid="u1", reader_role="staff", reader_name="Marie Durand", site="msp.example"
    )


async def test_only_a_reader_may_answer(versioned_client, not_a_reader, reply):
    response = await versioned_client.post(f"/api/v2/messages/{UID}/reply", json={"body": "Bonjour"})

    assert response.status_code == 403
    reply.assert_not_awaited()


async def test_someone_signed_out_may_not_answer(versioned_client, as_user, reply):
    as_user["caller"].return_value = (None, None)

    assert (await versioned_client.post(f"/api/v2/messages/{UID}/reply", json={"body": "Bonjour"})).status_code == 401


@pytest.mark.parametrize("refusal, status", [(Refused(409, "no_account"), 409), (Refused(422, "body"), 422)])
async def test_a_reply_the_sender_cannot_receive_is_refused_with_its_code(versioned_client, as_user, reply, refusal, status):
    reply.side_effect = refusal

    response = await versioned_client.post(f"/api/v2/messages/{UID}/reply", json={"body": "Bonjour"})

    assert (response.status_code, response.json()["detail"]["code"]) == (status, refusal.code)
