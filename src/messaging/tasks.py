"""The package's Celery tasks; registered by name in backend/celery.py, messaging not being a Django app."""
import asyncio
import uuid

from celery import shared_task

from messaging import feeds, maintenance, notify


@shared_task
def notify_readers(message_uid: str) -> None:
    asyncio.run(notify.notify(uuid.UUID(message_uid)))


@shared_task
def purge_expired() -> int:
    return asyncio.run(maintenance.purge_all())


@shared_task
def sync_lists() -> dict:
    return asyncio.run(feeds.sync_all())
