"""Everything a submitted message goes through before an inbox holds it.

Refusals the sender can act on are explicit: a closed inbox, an audience they
are not part of, a body or a contact to correct, a proof of work to redo, too
many messages. Everything that would teach a spammer how to get through is
not: a filled honeypot, a form sent too fast, a blocked sender are accepted
and dropped, and a suspicious message is stored in quarantine. Either way the
sender sees the same answer as for a delivered message.
"""

import pytest

from messaging import bridges, inboxes, intake, live, models, ratelimit, store
from messaging.contact import Problem
from messaging.inboxes import Inbox, Reader
from messaging.intake import Refused, Submission, ip_hash, receive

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

    async def fake_settings(org_uid):
        return state["settings"]

    async def fake_entry_origin(inbox_uid):
        return {"effector": "Marie Durand", "type": "médecin généraliste", "facility": "MSP de Vedène"}

    async def fake_find_user_inbox(user_uid, *, org_uid):
        return state.get("sender_inbox")

    # A user inbox belongs to "owner"; who is an active member of which organization.
    state["members"] = {"org": {"owner", "u1"}}

    async def fake_readers(inbox_uid):
        return [Reader(uid="owner", email="owner@example.org", name="Owner", with_body=False)]

    async def fake_is_member(user_uid, org_uid):
        return user_uid in state["members"].get(org_uid, set())

    state["settings"] = inboxes.SiteSettings(entry_forms=True, user_inbox=True)
    monkeypatch.setattr(inboxes, "readers", fake_readers)
    monkeypatch.setattr(inboxes, "is_member", fake_is_member, raising=False)
    monkeypatch.setattr(inboxes, "find_user_inbox", fake_find_user_inbox)
    monkeypatch.setattr(inboxes, "site_settings", fake_settings)
    monkeypatch.setattr(inboxes, "entry_origin", fake_entry_origin)
    monkeypatch.setattr(inboxes, "inbox", fake_inbox)
    monkeypatch.setattr(bridges, "altcha_verify", fake_altcha)
    monkeypatch.setattr(ratelimit, "allow", fake_allow)
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: True)
    monkeypatch.setattr(bridges, "suggest_domain", lambda domain: None)
    state["notified"] = []
    state["published"] = []

    async def fake_publish(inbox_uid, change):
        state["published"].append((inbox_uid, change))

    monkeypatch.setattr(live, "publish", fake_publish)
    monkeypatch.setattr(bridges, "enqueue_notification", lambda uid: state["notified"].append(uid))
    return state


def _sub(**overrides) -> Submission:
    fields = dict(
        inbox_uid="i1",
        name="Jean Dupont",
        email="jean@example.org",
        phone=None,
        body="Bonjour, une question.",
        altcha="solved",
        website="",
        elapsed_ms=8000,
    )
    return Submission(**(fields | overrides))


async def _stored(quarantined=False):
    return await store.listing(["i1"], org_uid="org", quarantined=quarantined)


async def _refusal(submission, **kwargs) -> Refused:
    with pytest.raises(Refused) as refused:
        await receive(submission, ip=IP, org="org", user_uid=kwargs.get("user_uid"), role=kwargs.get("role"))
    return refused.value


async def test_a_message_is_stored_cleaned_with_its_sender(world):
    uid = await receive(_sub(body="  Bonjour‮  ", phone="06 12 34 56 78"), ip=IP, org="org", user_uid=None, role=None)

    (message,) = await _stored()
    assert message.uid == uid
    assert (message.body, message.sender_email, message.sender_phone) == (
        "Bonjour",
        "jean@example.org",
        "+33612345678",
    )
    assert (message.org_uid, message.status, message.quarantine_reason) == ("org", "new", None)


async def test_the_sender_address_is_kept_only_as_a_keyed_hash(world):
    await receive(_sub(), ip=IP, org="org", user_uid=None, role=None)

    stored = await models.Message.objects.values_list("ip_hash", flat=True).aget()
    assert stored == ip_hash(IP) and IP not in stored


def test_the_address_hash_changes_every_month():
    from datetime import datetime

    january, february = datetime(2026, 1, 15), datetime(2026, 2, 15)

    assert ip_hash(IP, january) == ip_hash(IP, datetime(2026, 1, 31))
    assert ip_hash(IP, january) != ip_hash(IP, february)


async def test_the_readers_are_notified_of_a_stored_message_only(world):
    uid = await receive(_sub(), ip=IP, org="org", user_uid=None, role=None)
    await receive(_sub(website="robot"), ip=IP, org="org", user_uid=None, role=None)
    await store.replace_disposable_domains(["yopmail.com"])
    await receive(_sub(email="jean@yopmail.com"), ip=IP, org="org", user_uid=None, role=None)

    assert world["notified"] == [uid]


async def test_a_message_records_the_form_and_the_site_it_came_through(world):
    await receive(_sub(), ip=IP, org="org", user_uid=None, role=None, site="msp.example")

    (message,) = await _stored()
    assert (message.origin_kind, message.origin) == ("site", {"site": "msp.example"})


async def test_a_signed_in_sender_is_named_by_their_session_not_the_form(world):
    await receive(_sub(name="Dr Faux"), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    (message,) = await _stored()
    assert (message.sender_user_uid, message.sender_role, message.sender_name) == ("u1", "staff", "Marie Durand")


async def test_a_signed_out_sender_is_named_by_what_they_typed_cleaned(world):
    await receive(_sub(name="  Jean‮ \n Dupont "), ip=IP, org="org", user_uid=None, role=None)

    (message,) = await _stored()
    assert (message.sender_user_uid, message.sender_role, message.sender_name) == (None, None, "Jean Dupont")


@pytest.mark.parametrize("name, code", [(None, "missing"), ("  ‮ ", "missing"), ("x" * 101, "too_long")])
async def test_a_signed_out_sender_must_give_a_name_before_any_proof_of_work(world, name, code):
    refused = await _refusal(_sub(name=name))

    assert (refused.status, refused.code, refused.problems) == (422, "contact", [Problem("name", code)])
    assert world["altcha_calls"] == 0


async def test_a_missing_name_and_contact_are_told_together(world):
    refused = await _refusal(_sub(name=None, email=None, phone=None))

    assert refused.problems == [Problem("name", "missing"), Problem("contact", "missing")]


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
        await receive(_sub(), ip=IP, org="org", user_uid="u1" if role else None, role=role)
        assert len(await _stored()) == 1
    else:
        refused = await _refusal(_sub(), role=role)
        assert (refused.status, refused.code) == (403, "audience")


def _kind(world, kind, **overrides):
    world["inbox"] = world["inbox"].model_copy(update={"kind": kind} | overrides)


async def test_an_entry_message_records_whose_entry_it_was_written_to(world):
    _kind(world, "entry")

    await receive(_sub(), ip=IP, org="org", user_uid=None, role=None, site="msp.example")

    (message,) = await _stored()
    assert message.origin_kind == "entry"
    assert message.origin == {
        "site": "msp.example",
        "effector": "Marie Durand",
        "type": "médecin généraliste",
        "facility": "MSP de Vedène",
    }


async def test_an_entry_form_is_closed_when_the_site_turned_entry_forms_off(world):
    _kind(world, "entry")
    world["settings"] = inboxes.SiteSettings(entry_forms=False, user_inbox=True)

    refused = await _refusal(_sub())

    assert (refused.status, refused.code) == (404, "inbox_closed")


async def test_a_direct_message_needs_a_signed_in_sender(world):
    _kind(world, "user")

    refused = await _refusal(_sub())

    assert (refused.status, refused.code) == (403, "audience")


async def test_a_signed_in_user_may_send_a_direct_message(world):
    _kind(world, "user")

    await receive(_sub(), ip=IP, org="org", user_uid="u1", role="registered", user_name="Marie Durand")

    (message,) = await _stored()
    assert (message.origin_kind, message.sender_user_uid) == ("user", "u1")


async def test_a_member_who_opted_out_of_internal_messages_cannot_send_one(world):
    _kind(world, "user")
    world["sender_inbox"] = Inbox(uid="mine", kind="user", enabled=False, audience="public", org_uid="org")

    refused = await _refusal(_sub(), user_uid="u1", role="staff")

    assert (refused.status, refused.code) == (409, "direct_messages_off")
    assert await _stored() == []


async def test_a_member_who_opted_out_may_still_use_an_entry_or_site_form(world):
    _kind(world, "entry")
    world["sender_inbox"] = Inbox(uid="mine", kind="user", enabled=False, audience="public", org_uid="org")

    await receive(_sub(), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    assert len(await _stored()) == 1


async def test_direct_messages_are_closed_when_the_site_turned_them_off(world):
    _kind(world, "user")
    world["settings"] = inboxes.SiteSettings(entry_forms=True, user_inbox=False)

    refused = await _refusal(_sub(), user_uid="u1", role="registered")

    assert (refused.status, refused.code) == (404, "inbox_closed")


@pytest.mark.parametrize("trap", [{"website": "http://spam.example"}, {"elapsed_ms": 900}])
async def test_a_robot_is_answered_as_if_delivered_and_nothing_is_kept(world, trap):
    assert await receive(_sub(**trap), ip=IP, org="org", user_uid=None, role=None) is None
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

    assert await receive(_sub(), ip=IP, org="org", user_uid=None, role=None) is None
    assert await _stored() == [] and await _stored(quarantined=True) == []


async def test_a_message_with_a_listed_link_is_quarantined_with_that_link_flagged(world):
    await store.replace_blocklist("urlhaus", hosts=["evil.example"], urls=[])

    await receive(_sub(body="voir https://evil.example/x et https://ok.example"), ip=IP, org="org", user_uid=None, role=None)

    assert await _stored() == []
    (held,) = await _stored(quarantined=True)
    assert held.quarantine_reason == "flagged_link"
    assert [(link.host, link.flagged) for link in held.links] == [("evil.example", True), ("ok.example", False)]


async def test_a_disposable_address_is_quarantined(world):
    await store.replace_disposable_domains(["yopmail.com"])

    await receive(_sub(email="jean@yopmail.com"), ip=IP, org="org", user_uid=None, role=None)

    assert (await _stored(quarantined=True))[0].quarantine_reason == "disposable_email"


async def test_a_message_full_of_links_is_quarantined(world):
    body = " ".join(f"https://site{i}.example" for i in range(intake.MAX_LINKS + 1))

    await receive(_sub(body=body), ip=IP, org="org", user_uid=None, role=None)

    assert (await _stored(quarantined=True))[0].quarantine_reason == "many_links"


async def test_a_signed_in_sender_needs_no_email_or_phone_because_they_are_answered_in_the_app(world):
    await receive(_sub(email=None, phone=None), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    (message,) = await _stored()
    assert (message.sender_user_uid, message.sender_email, message.sender_phone) == ("u1", None, None)


async def test_a_contact_a_signed_in_sender_gives_is_still_checked(world):
    refused = await _refusal(_sub(email=None, phone="123"), user_uid="u1", role="staff")

    assert (refused.status, refused.problems) == (422, [Problem("phone", "invalid")])


async def test_a_signed_in_sender_is_limited_by_their_account_since_they_have_no_address(world, monkeypatch):
    keys = []

    async def record(key, *, limit, window_seconds):
        keys.append(key)
        return True

    monkeypatch.setattr(ratelimit, "allow", record)

    await receive(_sub(email=None, phone=None), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie")

    assert "sender:u1" in keys


async def test_a_stored_message_tells_its_inbox_readers_a_new_one_arrived(world):
    await receive(_sub(), ip=IP, org="org", user_uid=None, role=None)

    assert world["published"] == [("i1", "new")]


async def test_a_quarantined_message_is_announced_too_since_the_unwanted_tab_shows_it(world):
    await store.replace_disposable_domains(["yopmail.com"])

    await receive(_sub(email="jean@yopmail.com"), ip=IP, org="org", user_uid=None, role=None)

    assert world["published"] == [("i1", "new")]


async def test_a_dropped_robot_announces_nothing(world):
    await receive(_sub(website="robot"), ip=IP, org="org", user_uid=None, role=None)

    assert world["published"] == []


async def test_a_signed_in_sender_is_not_asked_for_a_proof_of_work(world):
    world["altcha"] = False

    await receive(_sub(altcha=""), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    assert len(await _stored()) == 1
    assert world["altcha_calls"] == 0


async def test_a_signed_out_sender_still_is(world):
    world["altcha"] = False

    refused = await _refusal(_sub(altcha=""))

    assert (refused.status, refused.code) == (400, "altcha")


async def test_a_signed_in_sender_who_writes_fast_is_not_taken_for_a_robot(world):
    await receive(_sub(elapsed_ms=500), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    assert len(await _stored()) == 1


async def test_an_inbox_stored_as_administrators_only_before_the_option_went_is_still_honoured(world):
    world["inbox"] = world["inbox"].model_copy(update={"audience": "administrator"})

    assert (await _refusal(_sub(), role="staff")).code == "audience"
    await receive(_sub(), ip=IP, org="org", user_uid="u1", role="administrator")
    assert len(await _stored()) == 1


# Each organization's messaging is its own: a message is written through a site, to one of that
# site's organization's inboxes, between members of that organization, and it belongs to it.


@pytest.mark.parametrize("kind", ["site", "entry"])
async def test_an_inbox_of_another_organization_is_closed_from_this_site(world, kind):
    _kind(world, kind, org_uid="other-org")

    refused = await _refusal(_sub())

    assert (refused.status, refused.code) == (404, "inbox_closed")
    assert await _stored() == []


async def test_a_direct_message_reaches_only_a_member_of_this_sites_organization(world):
    _kind(world, "user")
    world["members"] = {"org": {"u1"}, "other-org": {"owner"}}

    refused = await _refusal(_sub(), user_uid="u1", role="staff")

    assert (refused.status, refused.code) == (404, "inbox_closed")


async def test_a_direct_message_is_written_only_by_a_member_of_this_sites_organization(world):
    _kind(world, "user")
    world["members"] = {"org": {"owner"}, "other-org": {"u1"}}

    refused = await _refusal(_sub(), user_uid="u1", role="registered")

    assert (refused.status, refused.code) == (403, "audience")


async def test_a_members_inbox_of_another_organization_is_closed_from_this_site(world):
    # They belong to both, and have an inbox in each: this one is the other organization's.
    _kind(world, "user", org_uid="other-org")
    world["members"] = {"org": {"owner", "u1"}, "other-org": {"owner", "u1"}}

    refused = await _refusal(_sub(), user_uid="u1", role="staff")

    assert (refused.status, refused.code) == (404, "inbox_closed")
    assert await _stored() == []


async def test_a_direct_message_belongs_to_the_organization_of_the_site_and_the_inbox(world):
    _kind(world, "user")

    await receive(_sub(), ip=IP, org="org", user_uid="u1", role="staff", user_name="Marie Durand")

    (message,) = await store.listing(["i1"], org_uid="org")
    assert message.org_uid == "org"
