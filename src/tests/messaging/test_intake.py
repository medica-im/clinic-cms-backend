"""Everything a submitted message goes through before an inbox holds it.

Refusals the sender can act on are explicit: a closed inbox, an audience they
are not part of, a body or a contact to correct, a proof of work to redo, too
many messages. Everything that would teach a spammer how to get through is
not: a filled honeypot, a form sent too fast, a blocked sender are accepted
and dropped, and a suspicious message is stored in quarantine. Either way the
sender sees the same answer as for a delivered message.
"""

import pytest

from messaging import bridges, inboxes, intake, models, ratelimit, store
from messaging.contact import Problem
from messaging.inboxes import Inbox
from messaging.intake import Refused, Submission, ip_hash, receive

# The marker is said outright, see tests/messaging/test_store.py.
pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

IP = "203.0.113.7"


@pytest.fixture
def world(monkeypatch):
    """One open, public site inbox; every proof of work valid; no limit reached."""
    state = {
        "inbox": Inbox(uid="i1", kind="site", enabled=True, audience="public", org_uid="org"),
        "altcha": True,
        "altcha_calls": 0,
        "allowed": True,
    }

    async def fake_inbox(uid):
        return state["inbox"] if uid == state["inbox"].uid else None

    def fake_altcha(payload):
        state["altcha_calls"] += 1
        return state["altcha"]

    async def fake_allow(key, *, limit, window_seconds):
        return state["allowed"]

    monkeypatch.setattr(inboxes, "inbox", fake_inbox)
    monkeypatch.setattr(bridges, "altcha_verify", fake_altcha)
    monkeypatch.setattr(ratelimit, "allow", fake_allow)
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: True)
    monkeypatch.setattr(bridges, "suggest_domain", lambda domain: None)
    state["notified"] = []
    monkeypatch.setattr(bridges, "enqueue_notification", lambda uid: state["notified"].append(uid))
    return state


def _sub(**overrides) -> Submission:
    fields = dict(
        inbox_uid="i1",
        email="jean@example.org",
        phone=None,
        body="Bonjour, une question.",
        altcha="solved",
        website="",
        elapsed_ms=8000,
    )
    return Submission(**(fields | overrides))


async def _stored(quarantined=False):
    return await store.listing(["i1"], quarantined=quarantined)


async def _refusal(submission, **kwargs) -> Refused:
    with pytest.raises(Refused) as refused:
        await receive(submission, ip=IP, user_uid=kwargs.get("user_uid"), role=kwargs.get("role"))
    return refused.value


async def test_a_message_is_stored_cleaned_with_its_sender(world):
    uid = await receive(_sub(body="  Bonjour‮  ", phone="06 12 34 56 78"), ip=IP, user_uid=None, role=None)

    (message,) = await _stored()
    assert message.uid == uid
    assert (message.body, message.sender_email, message.sender_phone) == (
        "Bonjour",
        "jean@example.org",
        "+33612345678",
    )
    assert (message.org_uid, message.status, message.quarantine_reason) == ("org", "new", None)


async def test_the_sender_address_is_kept_only_as_a_keyed_hash(world):
    await receive(_sub(), ip=IP, user_uid=None, role=None)

    stored = await models.Message.objects.values_list("ip_hash", flat=True).aget()
    assert stored == ip_hash(IP) and IP not in stored


def test_the_address_hash_changes_every_month():
    from datetime import datetime

    january, february = datetime(2026, 1, 15), datetime(2026, 2, 15)

    assert ip_hash(IP, january) == ip_hash(IP, datetime(2026, 1, 31))
    assert ip_hash(IP, january) != ip_hash(IP, february)


async def test_the_readers_are_notified_of_a_stored_message_only(world):
    uid = await receive(_sub(), ip=IP, user_uid=None, role=None)
    await receive(_sub(website="robot"), ip=IP, user_uid=None, role=None)
    await store.replace_disposable_domains(["yopmail.com"])
    await receive(_sub(email="jean@yopmail.com"), ip=IP, user_uid=None, role=None)

    assert world["notified"] == [uid]


async def test_a_signed_in_sender_is_recorded(world):
    await receive(_sub(), ip=IP, user_uid="u1", role="staff")

    assert (await _stored())[0].sender_user_uid == "u1"


@pytest.mark.parametrize("inbox_uid", ["unknown", "i1"])
async def test_an_unknown_or_closed_inbox_is_a_404(world, inbox_uid):
    world["inbox"] = world["inbox"].model_copy(update={"enabled": False})

    refused = await _refusal(_sub(inbox_uid=inbox_uid))

    assert (refused.status, refused.code) == (404, "inbox_closed")


@pytest.mark.parametrize(
    "audience, role, allowed",
    [
        ("staff", None, False),
        ("staff", "registered", False),
        ("staff", "staff", True),
        ("staff", "superuser", True),
        ("administrator", "staff", False),
        ("administrator", "administrator", True),
        ("public", None, True),
    ],
)
async def test_the_inbox_audience_decides_who_may_write(world, audience, role, allowed):
    world["inbox"] = world["inbox"].model_copy(update={"audience": audience})

    if allowed:
        await receive(_sub(), ip=IP, user_uid="u1" if role else None, role=role)
        assert len(await _stored()) == 1
    else:
        refused = await _refusal(_sub(), role=role)
        assert (refused.status, refused.code) == (403, "audience")


@pytest.mark.parametrize("trap", [{"website": "http://spam.example"}, {"elapsed_ms": 900}])
async def test_a_robot_is_answered_as_if_delivered_and_nothing_is_kept(world, trap):
    assert await receive(_sub(**trap), ip=IP, user_uid=None, role=None) is None
    assert await _stored() == []


async def test_a_failed_proof_of_work_is_a_400(world):
    world["altcha"] = False

    refused = await _refusal(_sub())

    assert (refused.status, refused.code) == (400, "altcha")
    assert await _stored() == []


async def test_a_contact_to_correct_is_a_422_and_spends_no_proof_of_work(world):
    refused = await _refusal(_sub(email=None, phone=None))

    assert (refused.status, refused.code, refused.problems) == (422, "contact", [Problem("contact", "missing")])
    assert world["altcha_calls"] == 0


@pytest.mark.parametrize("body", ["", "   ‮  ", "x" * 5001])
async def test_an_empty_or_too_long_body_is_a_422(world, body):
    refused = await _refusal(_sub(body=body))

    assert (refused.status, refused.code) == (422, "body")


async def test_too_many_messages_is_a_429(world):
    world["allowed"] = False

    refused = await _refusal(_sub())

    assert (refused.status, refused.code) == (429, "rate_limited")
    assert await _stored() == []


async def test_a_blocked_sender_is_answered_as_if_delivered_and_nothing_is_kept(world):
    await store.block_sender("i1", email="jean@example.org", ip_hash=None)

    assert await receive(_sub(), ip=IP, user_uid=None, role=None) is None
    assert await _stored() == [] and await _stored(quarantined=True) == []


async def test_a_message_with_a_listed_link_is_quarantined_with_that_link_flagged(world):
    await store.replace_blocklist("urlhaus", hosts=["evil.example"], urls=[])

    await receive(_sub(body="voir https://evil.example/x et https://ok.example"), ip=IP, user_uid=None, role=None)

    assert await _stored() == []
    (held,) = await _stored(quarantined=True)
    assert held.quarantine_reason == "flagged_link"
    assert [(link.host, link.flagged) for link in held.links] == [("evil.example", True), ("ok.example", False)]


async def test_a_disposable_address_is_quarantined(world):
    await store.replace_disposable_domains(["yopmail.com"])

    await receive(_sub(email="jean@yopmail.com"), ip=IP, user_uid=None, role=None)

    assert (await _stored(quarantined=True))[0].quarantine_reason == "disposable_email"


async def test_a_message_full_of_links_is_quarantined(world):
    body = " ".join(f"https://site{i}.example" for i in range(intake.MAX_LINKS + 1))

    await receive(_sub(body=body), ip=IP, user_uid=None, role=None)

    assert (await _stored(quarantined=True))[0].quarantine_reason == "many_links"
