"""The site's messaging settings, its contact inbox, and what the contact page is told.

Administrators and superusers of the site manage them; the role comes from
this site's graph, as for the invitation settings.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from api.auth import check_cookie_jwt
from api.neo4j_auth import get_neo4j_role
from api.utils import get_site_from_request
from facility.models import Organization
from messaging import inboxes, store
from messaging.inboxes import ChosenAudience, Inbox, Member, Reader, SiteSettings
from messaging.intake import may_write

logger = logging.getLogger(__name__)

router = APIRouter()

Jwt = Annotated[dict | None, Depends(check_cookie_jwt)]
MANAGERS = {"administrator", "superuser"}


class SiteSettingsOut(BaseModel):
    settings: SiteSettings
    contact_inbox: Inbox
    readers: list[Reader]


class SiteSettingsPatch(BaseModel):
    entry_forms: bool | None = None
    user_inbox: bool | None = None
    retention_months: int | None = Field(default=None, ge=1, le=60)
    contact_enabled: bool | None = None
    contact_audience: ChosenAudience | None = None
    # The whole list: users left out stop reading the contact inbox.
    contact_readers: list[str] | None = None


class ContactInbox(BaseModel):
    """The inbox the contact form posts to, given only when this visitor may write to it."""
    uid: str | None
    open: bool
    # How long the site keeps messages, which the form tells whoever writes.
    retention_months: int | None = None


@router.get("/site-messages")
async def site_messages(request: Request, jwt: Jwt) -> list[store.Metadata]:
    """What the organization's messages are, never what they say: reading one takes
    being a reader of its inbox, which no role grants."""
    return await store.metadata(await _manager(request, jwt))


async def caller_role(request: Request, jwt: dict | None) -> str | None:
    return await get_neo4j_role(jwt, await get_site_from_request(request)) if jwt else None


async def org_uid(request: Request) -> str:
    site = await get_site_from_request(request)
    try:
        organization = await Organization.objects.aget(site=site)
    except Organization.DoesNotExist:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No organization for this site")
    if not organization.neomodel_uid:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="The organization has no entry")
    return organization.neomodel_uid.hex


async def _manager(request: Request, jwt: dict | None) -> str:
    role = await caller_role(request, jwt)
    if role not in MANAGERS:
        logger.warning("refused %s %s for role=%r", request.method, request.url.path, role)
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return await org_uid(request)


async def _out(org: str) -> SiteSettingsOut:
    contact = await inboxes.site_inbox(org)
    return SiteSettingsOut(
        settings=await inboxes.site_settings(org),
        contact_inbox=contact,
        readers=await inboxes.readers(contact.uid),
    )


@router.get("/site-settings")
async def get_site_settings(request: Request, jwt: Jwt) -> SiteSettingsOut:
    return await _out(await _manager(request, jwt))


@router.patch("/site-settings")
async def update_site_settings(change: SiteSettingsPatch, request: Request, jwt: Jwt) -> SiteSettingsOut:
    org = await _manager(request, jwt)
    settings = change.model_dump(include={"entry_forms", "user_inbox", "retention_months"}, exclude_none=True)
    if settings:
        await inboxes.update_site_settings(org, **settings)
    if change.contact_enabled is not None or change.contact_audience is not None:
        contact = await inboxes.site_inbox(org)
        await inboxes.update_inbox(contact.uid, enabled=change.contact_enabled, audience=change.contact_audience)
    if change.contact_readers is not None:
        await inboxes.set_site_inbox_readers(org, change.contact_readers)
    return await _out(org)


@router.get("/site-members")
async def site_members(request: Request, jwt: Jwt, q: str = "") -> list[Member]:
    """The organization's active members matching `q`, for picking the contact inbox's readers."""
    return await inboxes.members(await _manager(request, jwt), q)


@router.get("/contact-inbox")
async def contact_inbox(request: Request, jwt: Jwt) -> ContactInbox:
    org = await org_uid(request)
    contact = await inboxes.find_site_inbox(org)
    if contact is None or not contact.enabled or not may_write(contact.audience, await caller_role(request, jwt)):
        return ContactInbox(uid=None, open=False)
    return ContactInbox(uid=contact.uid, open=True, retention_months=(await inboxes.site_settings(org)).retention_months)
