"""When an entry's page last changed, computed from every record the page is made of.

The page spans the Entry node, its Effector (the name), its Facility (the
address), its Schedules (opening hours) and, in Postgres, its Contact with the
phones, emails, websites and social networks hanging off it. The date is the
latest of their stamps, read at the time it is asked for and never stored: a
stored one has to be written by every path that touches any of those records,
and the first path that forgets makes it lie.

A child row's save does not move the Contact's own `updatedAt`; only a delete
does (the post_delete receiver in addressbook.models). Reading the Contact alone
therefore misses every edit and sees only deletions, so the children are read
too.
"""
from django.db.models import Max
from pydantic import BaseModel

from api.graph import read

CHILD_MODELS = ("PhoneNumber", "Email", "Website", "SocialNetwork")


class SitemapEntry(BaseModel):
    slug: str
    lastmod: int


def latest(*stamps: int | None) -> int:
    """The most recent stamp; a record with none (None) has not changed, it does not win as a 0."""
    return max((stamp for stamp in stamps if stamp), default=0)


def _millis(stamp) -> int:
    return int(stamp.timestamp() * 1000)


async def contact_stamps(entry_uids: list[str]) -> dict[str, int]:
    """The last Postgres edit for each entry that has a Contact, in milliseconds, keyed by hex uid.

    One query for the contacts and one per child model, whatever the number of
    entries.
    """
    from addressbook import models

    uids = {uid for uid in entry_uids if uid}
    if not uids:
        return {}
    stamps: dict[str, int] = {}

    def keep(uid, stamp):
        if stamp is not None:
            stamps[uid.hex] = max(stamps.get(uid.hex, 0), _millis(stamp))

    async for row in models.Contact.objects.filter(neomodel_uid__in=uids).values("neomodel_uid", "updatedAt"):
        keep(row["neomodel_uid"], row["updatedAt"])
    for name in CHILD_MODELS:
        rows = (
            getattr(models, name)
            .objects.filter(contact__neomodel_uid__in=uids)
            .values("contact__neomodel_uid")
            .annotate(last=Max("updatedAt"))
        )
        async for row in rows:
            keep(row["contact__neomodel_uid"], row["last"])
    return stamps


async def sitemap_entries(directory_name: str) -> list[SitemapEntry]:
    """Every entry a visitor of this site can open, with the date its page last changed.

    The site's own directory is always public; so is a sibling of the same
    organization (owned by the same entry) whose minimum role is anonymous, the
    rule of the entries list (REACHABLE_DIRECTORY). An entry is active, public
    (a staff-only page answers 404 to the public) and has a slug; one held by
    several of those directories is listed once. The directory's own entry is
    included even when the directory does not list it: it is left out of the
    list, its page is public all the same.
    """
    rows = await read(
        """
        MATCH (own:Directory {name: $directory})
        MATCH (d:Directory)
        WHERE d = own
           OR ((own)-[:OWNED_BY]->(:Entry)<-[:OWNED_BY]-(d) AND coalesce(d.minimum_role, 'anonymous') = 'anonymous')
        MATCH (d)-[:HAS_ENTRY]->(e:Entry)
        WHERE e.active = true AND coalesce(e.access, 'anonymous') = 'anonymous' AND e.slug IS NOT NULL
        RETURN DISTINCT e.uid AS uid, e.slug AS slug
        ORDER BY slug
        """,
        directory=directory_name,
    )
    modified = await page_modified_at([row["uid"] for row in rows])
    return [SitemapEntry(slug=row["slug"], lastmod=modified.get(row["uid"], 0)) for row in rows]


async def page_modified_at(entry_uids: list[str]) -> dict[str, int]:
    """When each entry's page last changed, in milliseconds, keyed by uid.

    The one definition of that date: the sitemap and the administrative table
    both read it. An entry with no stamp anywhere is absent from the result
    rather than dated 0, which would sort as 1970.

    Three queries for any number of entries: the graph, and Postgres for the
    contacts and one per child model.
    """
    uids = [uid for uid in entry_uids if uid]
    if not uids:
        return {}
    rows = await read(
        """
        MATCH (e:Entry) WHERE e.uid IN $uids
        OPTIONAL MATCH (e)-[:HAS_EFFECTOR]->(p:Effector)
        OPTIONAL MATCH (e)-[:HAS_FACILITY]->(f:Facility)
        OPTIONAL MATCH (e)-[:HAS_SCHEDULE]->(s:Schedule)
        RETURN e.uid AS uid, e.updatedAt AS entry, p.updatedAt AS person,
               f.updatedAt AS place, max(s.updatedAt) AS schedule
        """,
        uids=uids,
    )
    postgres = await contact_stamps(uids)
    modified: dict[str, int] = {}
    for row in rows:
        stamp = latest(row["entry"], row["person"], row["place"], row["schedule"], postgres.get(row["uid"]))
        if stamp:
            modified[row["uid"]] = max(modified.get(row["uid"], 0), stamp)
    return modified
