import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')

app = Celery('backend')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
# Not a Django app, so autodiscover_tasks() does not look there.
app.autodiscover_tasks(["messaging"])

# Run by the beat embedded in the worker (`celery worker -B`); times are UTC.
app.conf.beat_schedule = {
    "messaging-purge-expired": {"task": "messaging.tasks.purge_expired", "schedule": crontab(hour=3, minute=30)},
    "messaging-sync-lists": {"task": "messaging.tasks.sync_lists", "schedule": crontab(hour=4, minute=0)},
}
