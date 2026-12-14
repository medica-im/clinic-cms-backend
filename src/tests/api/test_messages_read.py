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
        patch("api.routers.messages.site_org", AsyncMock(return_value="org")) as site_org,
    ):
        yield {"caller": who, "readers": readers, "site_org": site_org}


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
    listing.assert_awaited_once_with(["i1"], org_uid="org", quarantined=True)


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
        patch.object(store, "unwanted_counts", AsyncMock(return_value={"i1": 2})),
    ):
        response = await versioned_client.get("/api/v2/me/inboxes")

    assert response.json() == [
        {"inbox": INBOX.model_dump(), "unread": 3, "unwanted": 2, "with_body": False, "notify": True, "entry": None}
    ]


async def test_an_entry_inbox_says_which_entry_it_is_for(versioned_client, as_user):
    entry_inbox = INBOX.model_copy(update={"kind": "entry"})
    about = {"effector": "Marie Durand", "type": "médecin généraliste", "facility": "MSP de Vedène"}
    with (
        patch.object(inboxes, "inboxes_read_by", AsyncMock(return_value=[entry_inbox])),
        patch.object(inboxes, "entry_origin", AsyncMock(return_value=about)),
        patch.object(store, "unread_counts", AsyncMock(return_value={"i1": 0})),
        patch.object(store, "unwanted_counts", AsyncMock(return_value={"i1": 0})),
    ):
        response = await versioned_client.get("/api/v2/me/inboxes")

    assert response.json()[0]["entry"] == about


@pytest.mark.parametrize(
    "choice, given",
    [
        ({"with_body": True}, {"notify": None, "with_body": True}),
        ({"notify": False}, {"notify": False, "with_body": None}),
        ({"notify": True, "with_body": False}, {"notify": True, "with_body": False}),
    ],
)
async def test_a_reader_chooses_whether_they_are_emailed_and_with_the_message(versioned_client, as_user, choice, given):
    with patch.object(inboxes, "set_reader_prefs", AsyncMock()) as set_reader_prefs:
        response = await versioned_client.patch("/api/v2/me/inboxes/i1", json=choice)

    assert response.status_code == 204
    set_reader_prefs.assert_awaited_once_with("i1", "u1", **given)


async def test_a_choice_naming_nothing_is_a_422(versioned_client, as_user):
    assert (await versioned_client.patch("/api/v2/me/inboxes/i1", json={})).status_code == 422


async def test_that_choice_is_a_403_for_someone_who_does_not_read_it(versioned_client, as_user):
    with patch.object(inboxes, "set_reader_prefs", AsyncMock(side_effect=LookupError)):
        assert (await versioned_client.patch("/api/v2/me/inboxes/i1", json={"with_body": True})).status_code == 403


@pytest.fixture
def reply():
    from api.routers.messages import Sender
    from messaging import intake

    who = Sender(role="staff", user_uid="u1", name="Marie Durand", site="msp.example", org="org")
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


@pytest.fixture
def published():
    from messaging import live

    with patch.object(live, "publish", AsyncMock()) as publish:
        yield publish


async def test_changing_a_status_tells_the_readers_of_that_inbox(versioned_client, as_user, published):
    with patch.object(store, "set_status", AsyncMock()):
        await versioned_client.patch(f"/api/v2/messages/{UID}", json={"status": "read"})

    published.assert_awaited_once_with("i1", "changed", sender_uid=None)


async def test_deleting_or_reporting_a_message_tells_them_it_is_gone(versioned_client, as_user, published):
    with patch.object(store, "delete", AsyncMock()), patch.object(store, "mark_spam", AsyncMock()):
        await versioned_client.delete(f"/api/v2/messages/{UID}")
        await versioned_client.post(f"/api/v2/messages/{UID}/spam")

    assert [(c.args, c.kwargs) for c in published.await_args_list] == [
        (("i1", "removed"), {"sender_uid": None}),
        (("i1", "removed"), {"sender_uid": None}),
    ]


async def test_a_refused_change_tells_nobody(versioned_client, not_a_reader, published):
    await versioned_client.delete(f"/api/v2/messages/{UID}")

    published.assert_not_awaited()


class FakePubSub:
    async def subscribe(self, channel):
        self.channel = channel

    async def unsubscribe(self, channel):
        pass

    async def aclose(self):
        pass


class FakeRedis:
    def __init__(self, *args, **kwargs):
        pass

    def pubsub(self):
        return FakePubSub()

    async def aclose(self):
        pass


async def test_someone_signed_out_gets_no_stream_of_events(versioned_client, as_user):
    as_user["caller"].return_value = (None, None)

    assert (await versioned_client.get("/api/v2/me/messages/events")).status_code == 401


async def test_a_signed_in_user_gets_a_stream_of_the_changes_of_the_inboxes_they_read(versioned_client, as_user, monkeypatch):
    import redis.asyncio as aioredis

    from messaging import live

    seen = {}

    async def fake_relay(pubsub, pick, event, is_disconnected, stopping):
        seen.update(event=event, pick=pick, channel=pubsub.channel)
        yield "retry: 5000\n\n"

    monkeypatch.setattr(aioredis, "Redis", FakeRedis)
    with (
        patch("api.routers.messages.relay", fake_relay),
        patch.object(live, "for_reader", AsyncMock(return_value={"inbox_uid": "i1", "change": "new"})) as for_reader,
    ):
        response = await versioned_client.get("/api/v2/me/messages/events")
        answer = await seen["pick"]("raw")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert (seen["event"], seen["channel"]) == ("inbox", live.CHANNEL)
    assert answer == {"inbox_uid": "i1", "change": "new"}
    for_reader.assert_awaited_once_with("raw", "u1")


async def test_opening_a_message_records_that_this_reader_saw_it(versioned_client, as_user, published):
    with patch.object(store, "mark_seen", AsyncMock()) as seen:
        response = await versioned_client.post(f"/api/v2/messages/{UID}/seen")

    assert response.status_code == 204
    seen.assert_awaited_once_with(UID, "u1")
    published.assert_awaited_once_with("i1", "changed", sender_uid=None)


async def test_only_a_reader_may_say_they_saw_a_message(versioned_client, not_a_reader, published):
    with patch.object(store, "mark_seen", AsyncMock()) as seen:
        response = await versioned_client.post(f"/api/v2/messages/{UID}/seen")

    assert response.status_code == 403
    seen.assert_not_awaited()


async def test_a_readers_list_says_who_has_seen_each_message_in_a_shared_inbox(versioned_client, as_user):
    from datetime import datetime, timezone

    from messaging.store import Seen

    when = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)
    as_user["readers"].return_value = [
        Reader(uid="u1", email=None, name="Marie Durand", with_body=False),
        Reader(uid="u2", email=None, name="Paul Martin", with_body=False),
    ]
    with (
        patch.object(store, "listing", AsyncMock(return_value=[MESSAGE])),
        patch.object(store, "seen_by", AsyncMock(return_value=[Seen(user_uid="u2", seen_at=when)])),
        patch("api.routers.messages.user_profile.pictures_for", AsyncMock(return_value={"u2": {"sm": "/m/u2.jpg", "lg": "/m/u2.jpg"}})),
    ):
        response = await versioned_client.get("/api/v2/messages?inbox=i1")

    (message,) = response.json()
    assert message["seen_by"] == [
        {"user_uid": "u2", "name": "Paul Martin", "avatar": {"sm": "/m/u2.jpg", "lg": "/m/u2.jpg"}, "seen_at": when.isoformat().replace("+00:00", "Z")}
    ]
    assert message["shared"] is True


async def test_a_private_inbox_shows_no_one_else(versioned_client, as_user):
    with (
        patch.object(store, "listing", AsyncMock(return_value=[MESSAGE])),
        patch.object(store, "seen_by", AsyncMock(return_value=[])),
    ):
        response = await versioned_client.get("/api/v2/messages?inbox=i1")

    (message,) = response.json()
    assert message["shared"] is False and message["seen_by"] == []


async def test_the_sent_box_lists_what_the_user_wrote_with_where_it_stands(versioned_client, as_user):
    sent = MESSAGE.model_copy(update={"sender_user_uid": "u1", "origin_kind": "user"})
    as_user["readers"].return_value = [Reader(uid="u2", email="u2@x.org", name="Paul Martin", with_body=False)]
    with patch.object(store, "sent", AsyncMock(return_value=[sent])) as listing:
        response = await versioned_client.get("/api/v2/me/sent")

    assert response.status_code == 200
    (message,) = response.json()
    assert message["uid"] == str(UID)
    assert message["recipients"] == ["Paul Martin"]
    listing.assert_awaited_once_with("u1", org_uid="org")


async def test_the_sent_box_of_a_form_message_names_no_reader(versioned_client, as_user):
    sent = MESSAGE.model_copy(update={"sender_user_uid": "u1", "origin_kind": "site"})
    with patch.object(store, "sent", AsyncMock(return_value=[sent])):
        response = await versioned_client.get("/api/v2/me/sent")

    assert response.json()[0]["recipients"] == []


async def test_someone_signed_out_has_no_sent_box(versioned_client, as_user):
    as_user["caller"].return_value = (None, None)

    assert (await versioned_client.get("/api/v2/me/sent")).status_code == 401


@pytest.mark.parametrize("deleted, status", [(True, 204), (False, 404)])
async def test_the_sender_deletes_their_own_copy_only(versioned_client, as_user, deleted, status):
    with patch.object(store, "delete_sent", AsyncMock(return_value=deleted)) as delete_sent:
        response = await versioned_client.delete(f"/api/v2/me/sent/{UID}")

    assert response.status_code == status
    delete_sent.assert_awaited_once_with(UID, "u1")


# Each site reads its own organization's messaging only: a member of two organizations reads, on
# each site, that organization's inboxes, messages and sent box, and nothing of the other's.
OTHER_ORG_INBOX = Inbox(uid="i2", kind="site", enabled=True, audience="public", org_uid="other-org")
# A member of two organizations has a direct inbox in each.
MY_DIRECT_HERE = Inbox(uid="u-inbox", kind="user", enabled=True, audience="public", org_uid="org")
MY_DIRECT_THERE = Inbox(uid="u-inbox-2", kind="user", enabled=True, audience="public", org_uid="other-org")


async def test_a_site_shows_only_its_organizations_inboxes_and_counts(versioned_client, as_user):
    with (
        patch.object(
            inboxes, "inboxes_read_by", AsyncMock(return_value=[INBOX, OTHER_ORG_INBOX, MY_DIRECT_HERE, MY_DIRECT_THERE])
        ),
        patch.object(store, "unread_counts", AsyncMock(return_value={"i1": 1, "u-inbox": 2})) as unread,
        patch.object(store, "unwanted_counts", AsyncMock(return_value={"i1": 0, "u-inbox": 0})) as unwanted,
    ):
        response = await versioned_client.get("/api/v2/me/inboxes")

    assert [summary["inbox"]["uid"] for summary in response.json()] == ["i1", "u-inbox"]
    unread.assert_awaited_once_with(["i1", "u-inbox"], org_uid="org")
    unwanted.assert_awaited_once_with(["i1", "u-inbox"], org_uid="org")


async def test_a_site_lists_only_its_organizations_messages(versioned_client, as_user):
    with (
        patch.object(inboxes, "inboxes_read_by", AsyncMock(return_value=[INBOX, OTHER_ORG_INBOX])),
        patch.object(store, "listing", AsyncMock(return_value=[])) as listing,
    ):
        await versioned_client.get("/api/v2/messages")

    listing.assert_awaited_once_with(["i1"], org_uid="org", quarantined=False)


async def test_a_site_shows_as_sent_only_what_was_written_through_it(versioned_client, as_user):
    with patch.object(store, "sent", AsyncMock(return_value=[])) as sent:
        await versioned_client.get("/api/v2/me/sent")

    sent.assert_awaited_once_with("u1", org_uid="org")


@pytest.mark.parametrize(
    "method, url, body",
    [
        ("patch", f"/api/v2/messages/{UID}", {"status": "read"}),
        ("delete", f"/api/v2/messages/{UID}", None),
        ("post", f"/api/v2/messages/{UID}/spam", None),
        ("post", f"/api/v2/messages/{UID}/seen", None),
        ("post", f"/api/v2/messages/{UID}/reply", {"body": "Bonjour"}),
    ],
)
async def test_a_message_of_another_organization_is_not_found_from_this_site(
    versioned_client, as_user, method, url, body
):
    as_user["site_org"].return_value = "other-org"

    assert (await _call(versioned_client, method, url, body)).status_code == 404
