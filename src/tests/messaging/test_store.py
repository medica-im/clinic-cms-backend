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

# The marker is said outright: pytest-django builds the test database only for
# tests that ask for one by marker or fixture argument, and the autouse `roles`
# fixture asks indirectly, so without it these would run on the real database.
pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

INBOX = "inbox-1"
OTHER = "inbox-2"
ORG = "org"


def _new(**overrides) -> NewMessage:
    fields = dict(
        inbox_uid=INBOX,
        org_uid=ORG,
        sender_user_uid=None,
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


async def test_an_unknown_message_is_none():
    assert await store.get(uuid.uuid4()) is None


async def test_a_message_with_no_way_to_answer_is_refused_by_the_database():
    with pytest.raises(IntegrityError):
        await store.add(_new(sender_email=None, sender_phone=None))


async def test_an_inbox_lists_its_messages_newest_first():
    first = await store.add(_new(body="un"))
    second = await store.add(_new(body="deux"))
    await store.add(_new(inbox_uid=OTHER))

    assert [m.uid for m in await store.listing([INBOX])] == [second, first]


async def test_quarantined_messages_are_listed_apart():
    kept = await store.add(_new())
    held = await store.add(_new(quarantine_reason="flagged_link"))

    assert [m.uid for m in await store.listing([INBOX])] == [kept]
    assert [m.uid for m in await store.listing([INBOX], quarantined=True)] == [held]


async def test_a_status_change_is_kept():
    uid = await store.add(_new())

    await store.set_status(uid, "answered")

    assert (await store.get(uid)).status == "answered"


async def test_a_deleted_message_is_gone_for_every_reader():
    uid = await store.add(_new())

    await store.delete(uid)

    assert await store.get(uid) is None
    assert await store.listing([INBOX]) == []


async def test_unread_counts_leave_out_read_deleted_and_quarantined_messages():
    await store.add(_new())
    await store.add(_new())
    await store.set_status(await store.add(_new()), "read")
    await store.delete(await store.add(_new()))
    await store.add(_new(quarantine_reason="disposable_email"))

    assert await store.unread_counts([INBOX, OTHER]) == {INBOX: 2, OTHER: 0}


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
