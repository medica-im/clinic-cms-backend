"""From a visitor's message to what a reader can open, with the real database and the real graph.

A message from a disposable address is not lost: it is held in the unwanted list of the inbox
it was sent to, which only that inbox's readers can open, and it sends no notification. An
inbox with no reader holds everything until one is named, and a reader named later reads what
came before, the unwanted list included.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from messaging import bridges, inboxes, intake, live, ratelimit, store
from messaging.intake import Submission, receive

pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

IP = "203.0.113.7"


@pytest.fixture(autouse=True)
def through_the_organizations_site():
    """Every request comes through the organization's own site."""
    with patch("api.routers.messages.site_org", AsyncMock(return_value="org")):
        yield


@pytest.fixture
async def site(neo4j_graph, monkeypatch):
    """One organization with three members; its contact inbox is open and read by nobody yet."""
    await neo4j_graph.cypher_query(
        """
        CREATE (org:Entry {uid: 'org'})
        CREATE (:Entry {uid: 'some-entry'})
        CREATE (:User {uid: 'alice', email: 'alice@example.org', name: 'Alice'})
               -[:HAS_ACCESS]->(:Access {active: true, role: 'staff'})-[:ACCESS_TO]->(org)
        CREATE (:User {uid: 'bob', email: 'bob@example.org', name: 'Bob'})
               -[:HAS_ACCESS]->(:Access {active: true, role: 'staff'})-[:ACCESS_TO]->(org)
        """
    )
    inbox = await inboxes.site_inbox("org")
    await inboxes.update_inbox(inbox.uid, enabled=True)

    notified = []

    async def allow(key, *, limit, window_seconds):
        return True

    monkeypatch.setattr(bridges, "altcha_verify", lambda payload: True)
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: True)
    monkeypatch.setattr(bridges, "suggest_domain", lambda domain: None)
    monkeypatch.setattr(bridges, "enqueue_notification", lambda uid: notified.append(uid))
    monkeypatch.setattr(ratelimit, "allow", allow)
    monkeypatch.setattr(live, "publish", AsyncMock())
    await store.replace_disposable_domains(["yopmail.com"])
    return {"inbox": inbox.uid, "notified": notified}


def _submission(inbox_uid, email, body="Bonjour, une question."):
    return Submission(
        inbox_uid=inbox_uid, name="Yop", email=email, body=body, altcha="solved", website="", elapsed_ms=8000
    )


async def _send(site, email):
    return await receive(_submission(site["inbox"], email), ip=IP, org="org", user_uid=None, role=None, site="msp.example")


async def _read(client, inbox_uid, reader, quarantined):
    with patch("api.routers.messages.caller", AsyncMock(return_value=("staff", reader))):
        return await client.get(f"/api/v2/messages?inbox={inbox_uid}&quarantined={str(quarantined).lower()}")


async def test_a_message_from_a_disposable_address_waits_in_the_unwanted_list_for_the_readers(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])

    uid = await _send(site, "yop@yopmail.com")

    assert uid is not None
    main = (await _read(versioned_client, site["inbox"], "alice", quarantined=False)).json()
    unwanted = (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).json()
    assert main == []
    assert [(m["uid"], m["quarantine_reason"], m["sender_email"]) for m in unwanted] == [
        (str(uid), "disposable_email", "yop@yopmail.com")
    ]


async def test_an_ordinary_message_is_in_the_main_list_and_notifies_the_readers(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])

    uid = await _send(site, "jean@example.org")

    main = (await _read(versioned_client, site["inbox"], "alice", quarantined=False)).json()
    assert [m["uid"] for m in main] == [str(uid)]
    assert (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).json() == []
    assert site["notified"] == [uid]


async def test_a_held_message_notifies_nobody(site):
    await inboxes.set_site_inbox_readers("org", ["alice"])

    await _send(site, "yop@yopmail.com")

    assert site["notified"] == []


async def test_only_a_reader_opens_either_list(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])
    await _send(site, "yop@yopmail.com")

    for quarantined in (False, True):
        assert (await _read(versioned_client, site["inbox"], "bob", quarantined)).status_code == 403
        assert (await _read(versioned_client, site["inbox"], "stranger", quarantined)).status_code == 403


async def test_an_inbox_nobody_reads_keeps_everything_until_a_reader_is_named(site, versioned_client):
    ordinary = await _send(site, "jean@example.org")
    held = await _send(site, "yop@yopmail.com")

    assert (await _read(versioned_client, site["inbox"], "alice", quarantined=False)).status_code == 403
    assert (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).status_code == 403

    await inboxes.set_site_inbox_readers("org", ["alice"])

    main = (await _read(versioned_client, site["inbox"], "alice", quarantined=False)).json()
    unwanted = (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).json()
    assert [m["uid"] for m in main] == [str(ordinary)]
    assert [m["uid"] for m in unwanted] == [str(held)]


async def test_a_reader_whose_access_ended_no_longer_opens_the_unwanted_list(site, versioned_client, neo4j_graph):
    await inboxes.set_site_inbox_readers("org", ["alice"])
    await _send(site, "yop@yopmail.com")

    await neo4j_graph.cypher_query("MATCH (:User {uid: 'alice'})-[:HAS_ACCESS]->(a:Access) SET a.active = false")

    assert (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).status_code == 403


async def test_what_the_list_shows_never_includes_another_inboxes_messages(site, versioned_client):
    other = await inboxes.entry_inbox("some-entry", org_uid="org")
    await inboxes.set_site_inbox_readers("org", ["alice"])
    await _send(site, "yop@yopmail.com")
    await store.add(
        store.NewMessage(
            inbox_uid=other.uid,
            org_uid="org",
            origin_kind="entry",
            origin={"site": "msp.example"},
            sender_user_uid=None,
            sender_role=None,
            sender_name="Elsewhere",
            sender_email="e@example.org",
            sender_phone=None,
            body="Ailleurs",
            links=[],
            quarantine_reason="disposable_email",
            ip_hash=None,
        )
    )

    unwanted = (await _read(versioned_client, site["inbox"], "alice", quarantined=True)).json()

    assert [m["sender_name"] for m in unwanted] == ["Yop"]
    assert json.dumps(unwanted).count("Elsewhere") == 0


async def test_the_reader_is_told_how_many_held_messages_wait_and_the_count_falls_as_they_are_opened(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])
    first = await _send(site, "yop@yopmail.com")
    await _send(site, "other@yopmail.com")
    await _send(site, "jean@example.org")

    async def summary():
        with patch("api.routers.messages.caller", AsyncMock(return_value=("staff", "alice"))):
            (item,) = (await versioned_client.get("/api/v2/me/inboxes")).json()
        return item["unread"], item["unwanted"]

    assert await summary() == (1, 2)

    await store.mark_seen(first, "alice")

    assert await summary() == (1, 1)


async def test_without_naming_an_inbox_a_reader_gets_every_inbox_they_read_and_no_other(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])
    await inboxes.update_site_settings("org", user_inbox=True)
    mine = await inboxes.user_inbox("alice", org_uid="org")
    bobs = await inboxes.user_inbox("bob", org_uid="org")
    from_form = await _send(site, "jean@example.org")
    direct = await receive(_submission(mine.uid, None), ip=IP, org="org", user_uid="bob", role="staff", user_name="Bob")
    await receive(_submission(bobs.uid, None), ip=IP, org="org", user_uid="alice", role="staff", user_name="Alice")

    with patch("api.routers.messages.caller", AsyncMock(return_value=("staff", "alice"))):
        everything = (await versioned_client.get("/api/v2/messages")).json()

    assert sorted(m["uid"] for m in everything) == sorted([str(from_form), str(direct)])
    assert {m["origin_kind"] for m in everything} == {"site", "user"}


async def test_without_naming_an_inbox_the_unwanted_of_every_inbox_are_listed_apart(site, versioned_client):
    await inboxes.set_site_inbox_readers("org", ["alice"])
    held = await _send(site, "yop@yopmail.com")
    await _send(site, "jean@example.org")

    with patch("api.routers.messages.caller", AsyncMock(return_value=("staff", "alice"))):
        unwanted = (await versioned_client.get("/api/v2/messages?quarantined=true")).json()

    assert [m["uid"] for m in unwanted] == [str(held)]


async def test_someone_who_reads_no_inbox_gets_an_empty_list_not_a_refusal(site, versioned_client):
    with patch("api.routers.messages.caller", AsyncMock(return_value=("staff", "stranger"))):
        response = await versioned_client.get("/api/v2/messages")

    assert (response.status_code, response.json()) == (200, [])
