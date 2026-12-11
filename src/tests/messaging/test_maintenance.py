"""The nightly upkeep: purging old messages, refreshing the lists.

Each organization's messages are purged after its own retention. A list is
replaced only by a list that looks like one: a feed that cannot be fetched,
or that suddenly has almost nothing in it, is broken rather than clean, and
the list it gave before stays in force.
"""

import pytest

from messaging import feeds, inboxes, maintenance, store
from messaging.inboxes import SiteSettings
from tests.messaging.test_store import _age, _new

# The marker is said outright, see tests/messaging/test_store.py.
pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

ENOUGH = [f"bad{i}.example" for i in range(feeds.MIN_ENTRIES)]


def _feed_text(lines):
    return "# a comment\n\n" + "\n".join(lines) + "\n"


def _fetcher(pages: dict):
    async def fetch(url):
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return page

    return fetch


@pytest.mark.no_db
def test_a_feed_is_its_lines_without_comments_or_blanks():
    assert feeds.parse(" a.example \n# no\n\nb.example\n") == ["a.example", "b.example"]


async def test_lists_are_refreshed_from_their_feeds():
    fetch = _fetcher(
        {
            feeds.SOURCES["phishing_database"].url: _feed_text(ENOUGH),
            feeds.SOURCES["openphish"].url: _feed_text([f"https://p{i}.example/x" for i in range(feeds.MIN_ENTRIES)]),
            feeds.DISPOSABLE_URL: _feed_text([f"trash{i}.example" for i in range(feeds.MIN_ENTRIES)]),
        }
    )

    counts = await feeds.sync_all(fetch)

    assert counts == {"phishing_database": feeds.MIN_ENTRIES, "openphish": feeds.MIN_ENTRIES, "disposable": feeds.MIN_ENTRIES}
    assert await store.flagged(["https://bad0.example/", "https://p1.example/x"]) == {
        "https://bad0.example/",
        "https://p1.example/x",
    }
    assert await store.is_disposable("trash3.example")


@pytest.mark.parametrize("broken", [OSError("down"), _feed_text(["only.example"])])
async def test_a_broken_feed_leaves_its_previous_list(broken):
    await store.replace_blocklist("phishing_database", hosts=["kept.example"], urls=[])
    fetch = _fetcher(
        {
            feeds.SOURCES["phishing_database"].url: broken,
            feeds.SOURCES["openphish"].url: OSError("down"),
            feeds.DISPOSABLE_URL: OSError("down"),
        }
    )

    counts = await feeds.sync_all(fetch)

    assert counts["phishing_database"] is None
    assert await store.flagged(["https://kept.example"]) == {"https://kept.example"}


async def test_each_organization_is_purged_after_its_own_retention(monkeypatch):
    retention = {"org": 12, "short": 3}

    async def fake_settings(org_uid):
        return SiteSettings(retention_months=retention[org_uid])

    monkeypatch.setattr(inboxes, "site_settings", fake_settings)
    kept = await store.add(_new(org_uid="org"))
    gone = await store.add(_new(org_uid="short"))
    await _age(kept, 4)
    await _age(gone, 4)

    assert await maintenance.purge_all() == 1

    assert await store.get(kept) is not None
    assert await store.get(gone) is None
