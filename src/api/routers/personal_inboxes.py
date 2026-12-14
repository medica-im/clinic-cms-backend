"""An entry's contact form, and a user's direct messages.

Both are opt-in, by the people they belong to, and only while the site offers
them (SiteSettings). An entry's form is controlled by its owners alone: its
creator is often an administrator or the person running the site, who must not
read a professional's mail. A direct message is addressed to a user who opted
in, and only a signed-in user may write one. What is read, changed or deleted
afterwards is the business of api/routers/messages.py.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from api import user_profile
from api.auth import check_cookie_jwt
from api.routers.messages import caller
from api.routers.site_settings import ContactInbox, org_uid
from messaging import inboxes
from messaging.inboxes import ChosenAudience, Inbox, Reader, Recipient
from messaging.intake import may_write

router = APIRouter()

Jwt = Annotated[dict | None, Depends(check_cookie_jwt)]

CLOSED = ContactInbox(uid=None, open=False)
STAFF_OR_HIGHER = {"staff", "administrator", "superuser"}


class PersonalInbox(BaseModel):
    # Whether the site offers this kind of inbox at all.
    available: bool
    inbox: Inbox | None
    readers: list[Reader]


class Recipients(BaseModel):
    recipients: list[Recipient]
    retention_months: int


class EntryInboxChange(BaseModel):
    enabled: bool | None = None
    audience: ChosenAudience | None = None


class DirectInboxChange(BaseModel):
    enabled: bool


async def _signed_in(request: Request, jwt: dict | None) -> str:
    _, user_uid = await caller(request, jwt)
    if user_uid is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return user_uid


async def _open(inbox: Inbox | None, org: str, role: str | None) -> ContactInbox:
    if inbox is None or inbox.org_uid != org or not inbox.enabled or not may_write(inbox.audience, role):
        return CLOSED
    return ContactInbox(uid=inbox.uid, open=True, retention_months=(await inboxes.site_settings(org)).retention_months)


async def _owner(entry_uid: str, request: Request, jwt: dict | None) -> None:
    if not await inboxes.is_owner(entry_uid, await _signed_in(request, jwt)):
        raise HTTPException(status.HTTP_403_FORBIDDEN)


@router.get("/entries/{entry_uid}/contact-inbox")
async def entry_contact_inbox(entry_uid: str, request: Request, jwt: Jwt) -> ContactInbox:
    org = await org_uid(request)
    if not (await inboxes.site_settings(org)).entry_forms:
        return CLOSED
    role, _ = await caller(request, jwt)
    return await _open(await inboxes.find_entry_inbox(entry_uid), org, role)


@router.get("/entries/{entry_uid}/inbox")
async def get_entry_inbox(entry_uid: str, request: Request, jwt: Jwt) -> PersonalInbox:
    await _owner(entry_uid, request, jwt)
    inbox = await inboxes.find_entry_inbox(entry_uid)
    return PersonalInbox(
        available=(await inboxes.site_settings(await org_uid(request))).entry_forms,
        inbox=inbox,
        readers=await inboxes.readers(inbox.uid) if inbox else [],
    )


@router.patch("/entries/{entry_uid}/inbox")
async def change_entry_inbox(entry_uid: str, change: EntryInboxChange, request: Request, jwt: Jwt) -> PersonalInbox:
    await _owner(entry_uid, request, jwt)
    org = await org_uid(request)
    if not (await inboxes.site_settings(org)).entry_forms:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="forms_off")
    inbox = await inboxes.entry_inbox(entry_uid, org_uid=org)
    changes = change.model_dump(exclude_none=True)
    if changes:
        inbox = await inboxes.update_inbox(inbox.uid, **changes)
    return PersonalInbox(available=True, inbox=inbox, readers=await inboxes.readers(inbox.uid))


@router.get("/users/{user_uid}/contact-inbox")
async def user_contact_inbox(user_uid: str, request: Request, jwt: Jwt) -> ContactInbox:
    org = await org_uid(request)
    _, me = await caller(request, jwt)
    if me is None or me == user_uid or not (await inboxes.site_settings(org)).user_inbox:
        return CLOSED
    # Direct messages stay between members of the site's organization.
    if not await inboxes.is_member(me, org):
        return CLOSED
    mine = await inboxes.find_user_inbox(me, org_uid=org)
    if mine is not None and not mine.enabled:
        return CLOSED
    try:
        # Direct messages are opt out: a member's inbox is created open the first time it is needed.
        inbox = await inboxes.user_inbox(user_uid, org_uid=org)
    except LookupError:
        return CLOSED
    return await _open(inbox, org, None)


@router.get("/me/direct-inbox")
async def get_direct_inbox(request: Request, jwt: Jwt) -> PersonalInbox:
    me = await _signed_in(request, jwt)
    org = await org_uid(request)
    available = (await inboxes.site_settings(org)).user_inbox
    try:
        inbox = await inboxes.user_inbox(me, org_uid=org) if available else await inboxes.find_user_inbox(me, org_uid=org)
    except LookupError:
        inbox = None
    return PersonalInbox(available=available, inbox=inbox, readers=[])


@router.patch("/me/direct-inbox")
async def change_direct_inbox(change: DirectInboxChange, request: Request, jwt: Jwt) -> PersonalInbox:
    me = await _signed_in(request, jwt)
    org = await org_uid(request)
    if not (await inboxes.site_settings(org)).user_inbox:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="direct_messages_off")
    try:
        mine = await inboxes.user_inbox(me, org_uid=org)
    except LookupError:
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    inbox = await inboxes.update_inbox(mine.uid, enabled=change.enabled)
    return PersonalInbox(available=True, inbox=inbox, readers=[])


@router.get("/direct-recipients")
async def direct_recipients(request: Request, jwt: Jwt, q: str = "") -> Recipients:
    """Who a staff member may write to: the members who opted in, by name. Below staff there
    is no such list, so no one can browse the site's members from here."""
    role, me = await caller(request, jwt)
    if me is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    if role not in STAFF_OR_HIGHER:
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    org = await org_uid(request)
    settings = await inboxes.site_settings(org)
    mine = await inboxes.find_user_inbox(me, org_uid=org)
    # Opting out of internal messages stops sending too.
    writes = settings.user_inbox and (mine is None or mine.enabled)
    found = await inboxes.direct_recipients(org, me, q) if writes else []
    shown = await user_profile.pictures_for([r.user_uid for r in found])
    found = [r.model_copy(update={"avatar": shown.get(r.user_uid)}) for r in found]
    return Recipients(recipients=found, retention_months=settings.retention_months)
