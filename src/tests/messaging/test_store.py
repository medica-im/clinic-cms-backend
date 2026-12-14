"""Messages in Postgres: what a reader lists, changes and deletes.

A deleted message disappears at once for every reader and is gone for good at
the next purge, as is any message older than the site's retention. Quarantined
messages are listed apart, so they never mix with the inbox.
"""

import uuid
from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.utils import timezone

from messaging import models, store
from messaging.store import NewMessage, StoredLink

# transaction=True: the async ORM runs its queries on another thread, which a
# test's wrapping transaction would not reach.
pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

INBOX = "inbox-1"
OTHER = "inbox-2"
ORG = "org"


def _new(**overrides) -> NewMessage:
    fields = dict(
        inbox_uid=INBOX,
        org_uid=ORG,
        origin_kind="site",
        origin={"site": "msp.example"},
        sender_user_uid=None,
        sender_role=None,
        sender_name="Jean Dupont",
        sender_email="jean@example.org",
        sender_phone=None,
        body="Bonjour",
        links=[],
        quarantine_reason=None,
        ip_hash="h1",
    )
    return NewMessage(**(fields | overrides))


async def _age(uid, months):
    await models.Message.objects.filter(uid=uid).aupdate(created_at=timezone.now() - timedelta(days=31 * months))


async def test_a_message_is_stored_and_read_back():
    link = StoredLink(url="https://example.org", host="example.org", host_ascii="example.org", flagged=False)
    uid = await store.add(_new(links=[link], sender_phone="+33612345678"))

    message = await store.get(uid)

    assert (message.inbox_uid, message.body, message.status) == (INBOX, "Bonjour", "new")
    assert message.sender_phone == "+33612345678"
    assert message.links == [link]


async def test_a_message_keeps_where_it_came_from_and_who_wrote_it():
    origin = {"site": "msp.example", "effector": "Marie Durand", "type": "Médecin généraliste", "facility": "MSP"}
    uid = await store.add(
        _new(origin_kind="entry", origin=origin, sender_user_uid="u1", sender_role="staff", sender_name="Paul Martin")
    )

    message = await store.get(uid)

    assert (message.origin_kind, message.origin) == ("entry", origin)
    assert (message.sender_user_uid, message.sender_role, message.sender_name) == ("u1", "staff", "Paul Martin")


async def test_the_metadata_of_an_organization_has_no_content():
    link = StoredLink(url="https://example.org", host="example.org", host_ascii="example.org", flagged=False)
    await store.add(_new(links=[link, link], sender_user_uid="u1", sender_role="staff"))
    await store.add(_new(quarantine_reason="flagged_link"))
    await store.add(_new(org_uid="other-org"))
    gone = await store.add(_new())
    await store.delete(gone)

    rows = await store.metadata(ORG)

    assert len(rows) == 2
    newest, oldest = rows
    assert (oldest.signed_in, oldest.sender_role, oldest.link_count, oldest.quarantine_reason) == (True, "staff", 2, None)
    assert (newest.signed_in, newest.link_count, newest.quarantine_reason) == (False, 0, "flagged_link")
    assert not {"body", "sender_name", "sender_email", "sender_phone", "links", "ip_hash"} & set(store.Metadata.model_fields)


async def test_an_unknown_message_is_none():
    assert await store.get(uuid.uuid4()) is None


async def test_a_message_with_no_way_to_answer_is_refused_by_the_database():
    with pytest.raises(IntegrityError):
        await store.add(_new(sender_email=None, sender_phone=None))


async def test_an_inbox_lists_its_messages_newest_first():
    first = await store.add(_new(body="un"))
    second = await store.add(_new(body="deux"))
    await store.add(_new(inbox_uid=OTHER))

    assert [m.uid for m in await store.listing([INBOX], org_uid=ORG)] == [second, first]


async def test_quarantined_messages_are_listed_apart():
    kept = await store.add(_new())
    held = await store.add(_new(quarantine_reason="flagged_link"))

    assert [m.uid for m in await store.listing([INBOX], org_uid=ORG)] == [kept]
    assert [m.uid for m in await store.listing([INBOX], org_uid=ORG, quarantined=True)] == [held]


async def test_a_status_change_is_kept():
    uid = await store.add(_new())

    await store.set_status(uid, "answered")

    assert (await store.get(uid)).status == "answered"


async def test_a_deleted_message_is_gone_for_every_reader():
    uid = await store.add(_new())

    await store.delete(uid)

    assert await store.get(uid) is None
    assert await store.listing([INBOX], org_uid=ORG) == []


async def test_unread_counts_leave_out_read_deleted_and_quarantined_messages():
    await store.add(_new())
    await store.add(_new())
    await store.set_status(await store.add(_new()), "read")
    await store.delete(await store.add(_new()))
    await store.add(_new(quarantine_reason="disposable_email"))

    assert await store.unread_counts([INBOX, OTHER], org_uid=ORG) == {INBOX: 2, OTHER: 0}


async def test_the_purge_removes_deleted_and_expired_messages_of_that_organization():
    recent = await store.add(_new())
    expired = await store.add(_new())
    deleted = await store.add(_new())
    elsewhere = await store.add(_new(org_uid="other-org"))
    await _age(expired, 13)
    await _age(elsewhere, 13)
    await store.delete(deleted)

    assert await store.purge(ORG, retention_months=12) == 2

    assert await store.get(recent) is not None
    assert await store.get(elsewhere) is not None


async def test_the_purge_never_expires_direct_messages_which_their_user_clears_when_they_choose():
    old_direct = await store.add(_new(origin_kind="user", sender_user_uid="u9"))
    old_site = await store.add(_new())
    cleared_direct = await store.add(_new(origin_kind="user"))
    await _age(old_direct, 40)
    await _age(old_site, 40)
    await store.delete(cleared_direct)

    assert await store.purge(ORG, retention_months=12) == 2

    assert await store.get(old_direct) is not None
    assert await store.get(old_site) is None


async def test_a_blocked_sender_is_known_by_email_or_by_address_hash():
    await store.block_sender(INBOX, email="spam@example.org", ip_hash=None)
    await store.block_sender(INBOX, email=None, ip_hash="bad")

    assert await store.is_blocked(INBOX, email="spam@example.org", ip_hash="h1")
    assert await store.is_blocked(INBOX, email="jean@example.org", ip_hash="bad")
    assert not await store.is_blocked(INBOX, email="jean@example.org", ip_hash="h1")
    assert not await store.is_blocked(OTHER, email="spam@example.org", ip_hash="bad")


async def test_marking_spam_blocks_its_sender_and_deletes_it():
    uid = await store.add(_new(sender_email="spam@example.org", ip_hash="bad"))

    assert await store.mark_spam(uid) == INBOX

    assert await store.get(uid) is None
    assert await store.is_blocked(INBOX, email="spam@example.org", ip_hash="other")
    assert await store.is_blocked(INBOX, email="other@example.org", ip_hash="bad")


async def test_marking_an_unknown_message_as_spam_blocks_nothing():
    assert await store.mark_spam(uuid.uuid4()) is None


async def test_a_disposable_domain_is_recognised():
    await store.replace_disposable_domains(["yopmail.com", "mailinator.com"])

    assert await store.is_disposable("yopmail.com")
    assert not await store.is_disposable("example.org")


async def test_links_are_flagged_by_host_or_by_whole_url():
    await store.replace_blocklist("urlhaus", hosts=["evil.example"], urls=["https://ok.example/phish"])

    assert await store.flagged(["https://evil.example/x", "https://ok.example/phish", "https://ok.example/"]) == {
        "https://evil.example/x",
        "https://ok.example/phish",
    }


async def test_replacing_a_source_leaves_the_other_sources():
    await store.replace_blocklist("urlhaus", hosts=["a.example"], urls=[])
    await store.replace_blocklist("openphish", hosts=["b.example"], urls=[])
    await store.replace_blocklist("urlhaus", hosts=["c.example"], urls=[])

    assert await store.flagged(["https://a.example", "https://b.example", "https://c.example"]) == {
        "https://b.example",
        "https://c.example",
    }


async def test_a_message_listed_to_its_readers_is_delivered_once():
    uid = await store.add(_new())
    assert (await store.get(uid)).delivered_at is None

    await store.listing([INBOX], org_uid=ORG)
    first = (await store.get(uid)).delivered_at
    await store.listing([INBOX], org_uid=ORG)

    assert first is not None
    assert (await store.get(uid)).delivered_at == first


async def test_seeing_a_message_records_each_reader_once_and_the_first_sight_is_the_read_time():
    uid = await store.add(_new())

    await store.mark_seen(uid, "r1")
    first = await store.get(uid)
    await store.mark_seen(uid, "r2")
    await store.mark_seen(uid, "r1")

    assert first.read_at is not None and first.delivered_at is not None
    assert (await store.get(uid)).read_at == first.read_at
    assert [s.user_uid for s in await store.seen_by(uid)] == ["r1", "r2"]


async def test_the_sent_box_keeps_a_message_its_recipient_deleted_until_the_sender_deletes_it():
    kept = await store.add(_new(sender_user_uid="me"))
    other = await store.add(_new(sender_user_uid="someone"))
    await store.delete(kept)

    assert [m.uid for m in await store.sent("me", org_uid=ORG)] == [kept]

    assert await store.delete_sent(kept, "me") is True
    assert await store.sent("me", org_uid=ORG) == []
    assert await store.delete_sent(other, "me") is False


async def test_the_purge_waits_for_both_sides_to_delete_a_member_s_message():
    both = await store.add(_new(sender_user_uid="me"))
    recipient_only = await store.add(_new(sender_user_uid="me"))
    visitor = await store.add(_new())
    for uid in (both, recipient_only, visitor):
        await store.delete(uid)
    await store.delete_sent(both, "me")
    await store.mark_seen(both, "r1")

    assert await store.purge(ORG, retention_months=12) == 2

    assert [m.uid for m in await store.sent("me", org_uid=ORG)] == [recipient_only]
    assert await models.MessageSeen.objects.acount() == 0


async def test_marking_a_message_delivered_keeps_the_first_time():
    uid = await store.add(_new())

    await store.mark_delivered(uid)
    first = (await store.get(uid)).delivered_at
    await store.mark_delivered(uid)

    assert first is not None and (await store.get(uid)).delivered_at == first


async def test_the_unwanted_count_is_the_held_messages_not_yet_looked_at():
    await store.add(_new())
    await store.add(_new(quarantine_reason="disposable_email"))
    seen = await store.add(_new(quarantine_reason="flagged_link"))
    gone = await store.add(_new(quarantine_reason="many_links"))
    await store.add(_new(inbox_uid=OTHER, quarantine_reason="disposable_email"))
    await store.mark_seen(seen, "r1")
    await store.delete(gone)

    assert await store.unwanted_counts([INBOX, OTHER, "empty"], org_uid=ORG) == {INBOX: 1, OTHER: 1, "empty": 0}


# Each message carries the organization it was written through, and a site reads only its own
# organization's: listings, counts and the sent box never cross from one organization to another.
OTHER_ORG = "other-org"


async def test_a_site_lists_only_its_organizations_messages_of_a_shared_inbox():
    mine = await store.add(_new())
    await store.add(_new(org_uid=OTHER_ORG))

    assert [m.uid for m in await store.listing([INBOX], org_uid=ORG)] == [mine]


async def test_a_site_counts_only_its_organizations_messages():
    await store.add(_new())
    await store.add(_new(org_uid=OTHER_ORG))
    await store.add(_new(org_uid=OTHER_ORG, quarantine_reason="many_links"))

    assert await store.unread_counts([INBOX], org_uid=ORG) == {INBOX: 1}
    assert await store.unwanted_counts([INBOX], org_uid=ORG) == {INBOX: 0}


async def test_a_site_shows_as_sent_only_what_was_written_through_its_organization():
    mine = await store.add(_new(sender_user_uid="me"))
    await store.add(_new(sender_user_uid="me", org_uid=OTHER_ORG))

    assert [m.uid for m in await store.sent("me", org_uid=ORG)] == [mine]
