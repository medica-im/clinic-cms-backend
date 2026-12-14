"""Answering a signed-in sender inside the app.

A signed-in sender may leave no email or phone: they are answered where they
write from. The reply is a message in their own inbox, from the reader who
answers, so it reaches them as any direct message does, and they can answer
back. It needs no opt-in, since it answers a message they wrote, and it opens
nothing to anyone else. A visitor has no inbox: they are answered by email or
phone.

A member who opted out of internal messages neither receives nor sends them
(decided 2026-12-14): a reply to them is refused, and so is one from them.
"""

import uuid
from datetime import datetime, timezone

import pytest

from messaging import bridges, inboxes, intake, live, store
from messaging.inboxes import Inbox
from messaging.intake import Refused, reply
from messaging.store import Message

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

THEIR_INBOX = Inbox(uid="their", kind="user", enabled=True, audience="public", org_uid="org")
OPTED_OUT = THEIR_INBOX.model_copy(update={"enabled": False})


def _original(**overrides) -> Message:
    fields = dict(
        uid=uuid.uuid4(),
        inbox_uid="site",
        org_uid="org",
        origin_kind="site",
        origin={"site": "msp.example"},
        sender_user_uid="u-sender",
        sender_role="staff",
        sender_name="Marie Durand",
        sender_email=None,
        sender_phone=None,
        body="Bonjour",
        links=[],
        status="read",
        quarantine_reason=None,
        created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
    )
    return Message(**(fields | overrides))


@pytest.fixture
def world(monkeypatch):
    state = {
        "original": _original(),
        "notified": [],
        "statuses": [],
        "made": [],
        "published": [],
        "theirs": THEIR_INBOX,
        "mine": None,
    }

    async def fake_get(uid):
        return state["original"] if uid == state["original"].uid else None

    async def fake_user_inbox(user_uid, *, org_uid):
        state["made"].append(user_uid)
        if state["theirs"] is None:
            raise LookupError(user_uid)
        return state["theirs"]

    async def fake_find_user_inbox(user_uid, *, org_uid):
        return state["mine"] if user_uid == "u-reader" else None

    async def fake_set_status(uid, status):
        state["statuses"].append((uid, status))

    async def fake_publish(inbox_uid, change):
        state["published"].append((inbox_uid, change))

    monkeypatch.setattr(live, "publish", fake_publish)
    monkeypatch.setattr(store, "get", fake_get)
    monkeypatch.setattr(store, "set_status", fake_set_status)
    monkeypatch.setattr(inboxes, "user_inbox", fake_user_inbox)
    monkeypatch.setattr(inboxes, "find_user_inbox", fake_find_user_inbox)
    monkeypatch.setattr(bridges, "enqueue_notification", lambda uid: state["notified"].append(uid))
    return state


async def _reply(world, body="Merci, voici la réponse.", **overrides):
    who = dict(reader_uid="u-reader", reader_role="administrator", reader_name="Paul Martin", site="msp.example")
    return await reply(world["original"].uid, body, **(who | overrides))


async def test_a_reply_lands_in_the_senders_inbox_from_the_reader(world):
    uid = await _reply(world)

    (message,) = await store.listing([THEIR_INBOX.uid], org_uid="org")
    assert message.uid == uid
    assert (message.origin_kind, message.origin) == ("user", {"site": "msp.example"})
    assert (message.sender_user_uid, message.sender_role, message.sender_name) == (
        "u-reader",
        "administrator",
        "Paul Martin",
    )
    assert (message.sender_email, message.sender_phone, message.org_uid) == (None, None, "org")


async def test_the_original_is_marked_answered_and_the_sender_is_notified(world):
    uid = await _reply(world)

    assert world["statuses"] == [(world["original"].uid, "answered")]
    assert world["notified"] == [uid]
    assert world["made"] == ["u-sender"]


async def test_a_reply_is_cleaned_like_any_message(world):
    await _reply(world, body="  Bonjour‮ voir https://exemple.org  ")

    (message,) = await store.listing([THEIR_INBOX.uid], org_uid="org")
    assert message.body == "Bonjour voir https://exemple.org"
    assert [link.host for link in message.links] == ["exemple.org"]


async def test_a_visitor_has_no_inbox_to_be_answered_in(world):
    world["original"] = _original(sender_user_uid=None, sender_role=None, sender_email="jean@example.org")

    with pytest.raises(Refused) as refused:
        await _reply(world)

    assert (refused.value.status, refused.value.code) == (409, "no_account")
    assert world["made"] == [] and world["notified"] == []


@pytest.mark.parametrize("body", ["", "   ‮ ", "x" * (intake.MAX_BODY + 1)])
async def test_an_empty_or_too_long_reply_is_refused(world, body):
    with pytest.raises(Refused) as refused:
        await _reply(world, body=body)

    assert (refused.value.status, refused.value.code) == (422, "body")
    assert world["statuses"] == []


async def test_the_sender_is_told_in_their_own_inbox_and_the_readers_that_it_is_answered(world):
    await _reply(world)

    assert world["published"] == [(THEIR_INBOX.uid, "new"), ("site", "changed")]


async def test_a_reply_to_someone_who_opted_out_of_internal_messages_is_refused(world):
    world["theirs"] = OPTED_OUT

    with pytest.raises(Refused) as refused:
        await _reply(world)

    assert (refused.value.status, refused.value.code) == (409, "direct_messages_off")
    assert await store.listing([OPTED_OUT.uid], org_uid="org") == []
    assert world["notified"] == [] and world["statuses"] == []


async def test_a_reader_who_opted_out_of_internal_messages_cannot_reply(world):
    world["mine"] = Inbox(uid="mine", kind="user", enabled=False, audience="public", org_uid="org")

    with pytest.raises(Refused) as refused:
        await _reply(world)

    assert (refused.value.status, refused.value.code) == (409, "direct_messages_off")
    assert world["made"] == [] and world["notified"] == []


async def test_a_sender_who_left_the_organization_cannot_be_answered_in_the_app(world):
    world["theirs"] = None

    with pytest.raises(Refused) as refused:
        await _reply(world)

    assert (refused.value.status, refused.value.code) == (409, "no_account")
    assert world["notified"] == [] and world["statuses"] == []
