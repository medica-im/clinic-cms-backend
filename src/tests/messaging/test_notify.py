"""The email that tells a reader a message arrived.

By default it only says there is one, who it is from, and where to read it.
A reader who chose so gets the message itself, with every link defanged: a
mail client turns a plain URL into a link, and the message is still the
sender's text. A reader gets at most one bare notice per inbox in ten minutes;
one who asked for the message gets each one. A quarantined message notifies
nobody.
"""

import uuid
from datetime import datetime, timezone

import pytest

from messaging import bridges, inboxes, notify, ratelimit, store
from messaging.inboxes import Reader
from messaging.notify import MailContext, compose, defang
from messaging.store import Message, StoredLink

SITE = MailContext(organization_id=7, site_url="https://msp.example", site_name="msp.example")


def _message(**overrides) -> Message:
    fields = dict(
        uid=uuid.uuid4(),
        inbox_uid="i1",
        org_uid="org",
        origin_kind="site",
        origin={"site": "msp.example"},
        sender_user_uid=None,
        sender_role=None,
        sender_name="Jean Dupont",
        sender_email="jean@example.org",
        sender_phone="+33612345678",
        body="Bonjour, voir https://evil.example/x",
        links=[StoredLink(url="https://evil.example/x", host="evil.example", host_ascii="evil.example", flagged=False)],
        status="new",
        quarantine_reason=None,
        created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
    )
    return Message(**(fields | overrides))


def _reader(uid="r1", with_body=False, email="r1@example.org", **prefs):
    return Reader(uid=uid, email=email, name=None, with_body=with_body, **prefs)


@pytest.mark.no_db
def test_links_are_defanged_and_the_rest_left_alone():
    assert defang("voir https://evil.example/x?a=1 et http://a.b.fr. Merci") == (
        "voir hxxps://evil[.]example/x?a=1 et hxxp://a[.]b[.]fr. Merci"
    )


@pytest.mark.no_db
def test_the_bare_notice_says_who_and_where_but_not_what():
    email = compose(_message(), _reader(), SITE)

    assert "msp.example" in email.subject
    assert "https://msp.example/web/messages" in email.text
    assert "jean@example.org" in email.text and "+33612345678" in email.text
    assert "Bonjour" not in email.text and "evil" not in email.text


@pytest.mark.no_db
def test_the_notice_says_where_from_who_and_when_in_paris_time():
    email = compose(_message(), _reader(), SITE)

    assert email.subject == "Nouveau message · Page Contact de msp.example"
    assert email.text.splitlines()[:4] == [
        "Vous avez reçu un message sur msp.example.",
        "Origine : Page Contact de msp.example",
        "De : Jean Dupont · identité non vérifiée — jean@example.org / +33612345678",
        "Le 11/12/2026 à 01:00",
    ]


@pytest.mark.no_db
def test_a_signed_in_sender_is_named_with_their_role_in_the_notice():
    message = _message(sender_user_uid="u1", sender_role="staff", sender_name="Marie Durand")

    assert "De : Marie Durand · Équipier — jean@example.org / +33612345678" in compose(message, _reader(), SITE).text


@pytest.mark.no_db
def test_the_full_notice_carries_the_message_defanged_with_a_warning():
    email = compose(_message(), _reader(with_body=True), SITE)

    assert "Bonjour, voir hxxps://evil[.]example/x" in email.text
    assert "https://evil" not in email.text
    assert "prudence" in email.text


@pytest.mark.no_db
def test_no_warning_without_links():
    email = compose(_message(body="Bonjour", links=[]), _reader(with_body=True), SITE)

    assert "prudence" not in email.text


@pytest.fixture
def world(monkeypatch):
    state = {"message": _message(), "readers": [_reader()], "sent": [], "allowed": {}}

    async def fake_get(uid):
        return state["message"] if state["message"] and uid == state["message"].uid else None

    async def fake_readers(inbox_uid):
        return state["readers"]

    async def fake_context(org_uid):
        return SITE

    async def fake_allow(key, *, limit, window_seconds):
        state["allowed"][key] = state["allowed"].get(key, 0) + 1
        return state["allowed"][key] <= limit

    async def fake_delivered(uid):
        state.setdefault("delivered", []).append(uid)

    monkeypatch.setattr(store, "mark_delivered", fake_delivered)
    monkeypatch.setattr(store, "get", fake_get)
    monkeypatch.setattr(inboxes, "readers", fake_readers)
    monkeypatch.setattr(bridges, "org_mail_context", fake_context)
    monkeypatch.setattr(bridges, "send_email", lambda to, subject, text, organization_id: state["sent"].append(to))
    monkeypatch.setattr(ratelimit, "allow", fake_allow)
    return state


pytestmark = pytest.mark.asyncio


@pytest.mark.no_db
async def test_each_reader_with_an_address_is_notified(world):
    world["readers"] = [_reader("a", email="a@x.fr"), _reader("b", email=None), _reader("c", email="c@x.fr")]

    await notify.notify(world["message"].uid)

    assert world["sent"] == ["a@x.fr", "c@x.fr"]


@pytest.mark.no_db
def test_a_reader_is_emailed_unless_they_said_otherwise():
    assert _reader().notify is True


@pytest.mark.no_db
async def test_a_reader_who_turned_email_off_is_not_emailed(world):
    world["readers"] = [_reader("a", email="a@x.fr", notify=False), _reader("b", email="b@x.fr")]

    await notify.notify(world["message"].uid)

    assert world["sent"] == ["b@x.fr"]


@pytest.mark.no_db
async def test_turning_email_off_does_not_spend_the_ten_minute_allowance(world):
    world["readers"] = [_reader("a", email="a@x.fr", notify=False)]

    await notify.notify(world["message"].uid)

    assert world["allowed"] == {}


@pytest.mark.no_db
async def test_a_bare_notice_at_most_once_in_ten_minutes_but_every_message_for_those_who_asked(world):
    world["readers"] = [_reader("a", email="a@x.fr"), _reader("b", with_body=True, email="b@x.fr")]

    await notify.notify(world["message"].uid)
    await notify.notify(world["message"].uid)

    assert world["sent"] == ["a@x.fr", "b@x.fr", "b@x.fr"]


@pytest.mark.no_db
@pytest.mark.parametrize("message", [None, "quarantined"])
async def test_an_unknown_deleted_or_quarantined_message_notifies_nobody(world, message):
    uid = world["message"].uid
    world["message"] = None if message is None else _message(uid=uid, quarantine_reason="flagged_link")

    await notify.notify(uid)

    assert world["sent"] == []


@pytest.mark.no_db
async def test_an_email_sent_to_a_reader_marks_the_message_delivered(world):
    await notify.notify(world["message"].uid)

    assert world["delivered"] == [world["message"].uid]


@pytest.mark.no_db
async def test_no_email_sent_means_not_delivered_by_email(world):
    world["readers"] = [_reader("a", email=None)]

    await notify.notify(world["message"].uid)

    assert world.get("delivered", []) == []
