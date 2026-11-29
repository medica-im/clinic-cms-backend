from fastapi import APIRouter, Request

from api.utils import get_directory
from directory.entry_dates import SitemapEntry, SitemapFacility
from directory.entry_dates import sitemap_entries as entries_of
from directory.entry_dates import sitemap_facilities as facilities_of

router = APIRouter()


@router.get("/sitemap/entries")
async def sitemap_entries(request: Request) -> list[SitemapEntry]:
    """The slug and last-modified date (ms) of each entry of this site's directory a visitor can open.

    Anonymous, like the pages it lists, and not cached: the date has to follow
    edits the cached entries list never hears of (emails, websites, schedules).
    """
    directory = await get_directory(request)
    return await entries_of(directory.name)


@router.get("/sitemap/facilities")
async def sitemap_facilities(request: Request) -> list[SitemapFacility]:
    """The uid, slug and last-modified date (ms) of each facility page a visitor can open.

    A facility is listed when an entry the sitemap lists is located there. Anonymous and
    not cached, for the same reason as the entries.
    """
    directory = await get_directory(request)
    return await facilities_of(directory.name)
