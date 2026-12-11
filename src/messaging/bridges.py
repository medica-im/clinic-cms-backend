"""What messaging still takes from the Django apps, all in one place.

The rest of the package imports none of them, so leaving Django means
replacing what this module provides, nothing else.
"""
import uuid

from api.altcha import verify as altcha_verify
from mailer.addresscheck import receives_mail, suggest_domain

__all__ = [
    "altcha_verify",
    "enqueue_notification",
    "org_mail_context",
    "receives_mail",
    "send_email",
    "suggest_domain",
]


async def org_mail_context(org_uid: str):
    """The organization whose Entry is `org_uid`: its mail account and its site's URL and name."""
    from facility.models import Organization
    from mailer.templating import organization_site_name, organization_site_url
    from messaging.notify import MailContext

    organization = await Organization.objects.select_related("site").aget(neomodel_uid=uuid.UUID(org_uid))
    domain = organization.site.domain
    return MailContext(
        organization_id=organization.id,
        site_url=organization_site_url(organization, domain),
        site_name=organization_site_name(organization, domain),
    )


def send_email(to: str, subject: str, text: str, organization_id: int | None) -> None:
    """Queued for the mailer, which sends with the organization's own account."""
    from mailer.tasks import send_single_email_task

    send_single_email_task.delay(to, subject, text, organization_id=organization_id)


def enqueue_notification(message_uid: uuid.UUID) -> None:
    from messaging.tasks import notify_readers

    notify_readers.delay(str(message_uid))
