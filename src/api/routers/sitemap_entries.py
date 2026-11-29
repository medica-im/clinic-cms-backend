from fastapi import APIRouter, Request

from api.utils import get_directory
from directory.entry_dates import SitemapEntry, sitemap_entries as entries_of

router = APIRouter()


@router.get("/sitemap/entries")
async def sitemap_entries(request: Request) -> list[SitemapEntry]:
    """The slug and last-modified date (ms) of each entry of this site's directory a visitor can open.

    Anonymous, like the pages it lists, and not cached: the date has to follow
    edits the cached entries list never hears of (emails, websites, schedules).
    """
    directory = await get_directory(request)
    return await entries_of(directory.name)
