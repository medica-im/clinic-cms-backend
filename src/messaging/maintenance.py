"""Removing what the retention no longer allows."""
from messaging import inboxes, store


async def purge_all() -> int:
    """Each organization's deleted and expired messages, after its own retention."""
    removed = 0
    for org in await store.organizations():
        settings = await inboxes.site_settings(org)
        removed += await store.purge(org, retention_months=settings.retention_months)
    return removed
