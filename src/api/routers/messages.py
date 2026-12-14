"""Messages sent to an inbox, and read by its readers.

messaging.intake decides what becomes of a submitted message. Reading is
decided by the inbox's readers alone: no role reads an inbox it does not name.
"""
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, model_validator

from api import user_profile
from api.auth import check_cookie_jwt
from api.neo4j_auth import get_neo4j_role, get_neo4j_user
from api.routers.site_settings import org_uid as site_org
from api.sse import relay
from api.utils import get_site_from_request
from messaging import inboxes, intake, live, store
from messaging.inboxes import Inbox
from messaging.intake import Refused, Submission
from messaging.store import Message, Status

router = APIRouter()

Jwt = Annotated[dict | None, Depends(check_cookie_jwt)]


class Accepted(BaseModel):
    accepted: bool = True


class StatusChange(BaseModel):
    status: Status


class InboxSummary(BaseModel):
    inbox: Inbox
    unread: int
    # Held back as unwanted and not looked at yet: what the « Indésirables » filter counts.
    unwanted: int
    with_body: bool
    notify: bool
    # For an entry inbox, whom it is about (person, occupation, place): an owner of several tells them apart.
    entry: dict[str, str] | None = None


class Viewer(BaseModel):
    """A reader who has seen a message. Their picture only for staff and above, like elsewhere."""
    user_uid: str
    name: str | None
    avatar: dict[str, str] | None = None
    seen_at: datetime


class ReaderMessage(Message):
    """A message as one of its readers sees it: who else has seen it, in an inbox several read."""
    shared: bool = False
    seen_by: list[Viewer] = []


class SentMessage(Message):
    """A message as its sender sees it. A direct message names its recipient; one sent to a form
    goes to a team, and the sender is not told who is on it."""
    recipients: list[str] = []


class Reply(BaseModel):
    body: str


class ReaderPrefs(BaseModel):
    """Either choice or both: the one left out is kept."""
    notify: bool | None = None
    with_body: bool | None = None

    @model_validator(mode="after")
    def names_a_choice(self) -> "ReaderPrefs":
        if self.notify is None and self.with_body is None:
            raise ValueError("notify or with_body")
        return self


async def caller(request: Request, jwt: dict | None) -> tuple[str | None, str | None]:
    """The signed-in sender's role on this site and their User uid; (None, None) for anyone else."""
    if not jwt:
        return None, None
    role = await get_neo4j_role(jwt, await get_site_from_request(request))
    user = await get_neo4j_user(jwt)
    return role, user.uid if user else None


@dataclass(frozen=True)
class Sender:
    """Who is posting, and through which site: what the form's own fields never decide."""
    role: str | None
    user_uid: str | None
    name: str | None
    site: str
    # The site's organization: the message is written to it, and belongs to it.
    org: str


async def sender(request: Request, jwt: dict | None) -> Sender:
    site = await get_site_from_request(request)
    org = await site_org(request)
    if not jwt:
        return Sender(role=None, user_uid=None, name=None, site=site.domain, org=org)
    user = await get_neo4j_user(jwt)
    if user is None:
        return Sender(role=None, user_uid=None, name=None, site=site.domain, org=org)
    return Sender(
        role=await get_neo4j_role(jwt, site), user_uid=user.uid, name=user.name, site=site.domain, org=org
    )


@router.post("/messages", status_code=status.HTTP_202_ACCEPTED)
async def post_message(
    submission: Submission,
    request: Request,
    jwt: Annotated[dict | None, Depends(check_cookie_jwt)],
) -> Accepted:
    """The same 202 whether the message was delivered, quarantined or dropped."""
    who = await sender(request, jwt)
    try:
        await intake.receive(
            submission,
            ip=request.client.host,
            user_uid=who.user_uid,
            role=who.role,
            user_name=who.name,
            site=who.site,
            org=who.org,
        )
    except Refused as refused:
        raise HTTPException(
            refused.status,
            detail={"code": refused.code, "problems": [asdict(p) for p in refused.problems or []]},
        )
    return Accepted()


async def _signed_in(request: Request, jwt: dict | None) -> str:
    _, user_uid = await caller(request, jwt)
    if user_uid is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return user_uid


async def _reader(inbox_uid: str, user_uid: str) -> None:
    if not any(r.uid == user_uid for r in await inboxes.readers(inbox_uid)):
        raise HTTPException(status.HTTP_403_FORBIDDEN)


def _of_org(inbox: Inbox, org: str) -> bool:
    """Every inbox belongs to one organization, a member's own included: they have one in each."""
    return inbox.org_uid == org


async def _readable_message(uid: uuid.UUID, request: Request, jwt: dict | None) -> Message:
    """A message the caller reads, written through this site's organization: another's is not found here."""
    user_uid = await _signed_in(request, jwt)
    message = await store.get(uid)
    if message is None or message.org_uid != await site_org(request):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    await _reader(message.inbox_uid, user_uid)
    return message


@router.get("/messages")
async def list_messages(
    request: Request, jwt: Jwt, inbox: str | None = None, quarantined: bool = False
) -> list[ReaderMessage]:
    """One inbox the caller reads, or, with none named, every inbox they read, newest first."""
    me = await _signed_in(request, jwt)
    org = await site_org(request)
    if inbox is None:
        uids = [i.uid for i in await inboxes.inboxes_read_by(me) if _of_org(i, org)]
        readers_of = {uid: await inboxes.readers(uid) for uid in uids}
    else:
        readers_of = {inbox: await inboxes.readers(inbox)}
        if not any(r.uid == me for r in readers_of[inbox]):
            raise HTTPException(status.HTTP_403_FORBIDDEN)
    if not readers_of:
        return []
    messages = await store.listing(list(readers_of), org_uid=org, quarantined=quarantined)
    role, _ = await caller(request, jwt)
    staff = role in {"staff", "administrator", "superuser"}
    out = []
    for message in messages:
        readers = readers_of[message.inbox_uid]
        shared = len(readers) > 1
        names = {r.uid: r.name or r.email for r in readers}
        seen = [s for s in await store.seen_by(message.uid) if s.user_uid in names] if shared else []
        pictures = await user_profile.pictures_for([s.user_uid for s in seen]) if seen and staff else {}
        out.append(
            ReaderMessage(
                **message.model_dump(),
                shared=shared,
                seen_by=[
                    Viewer(user_uid=s.user_uid, name=names[s.user_uid], avatar=pictures.get(s.user_uid), seen_at=s.seen_at)
                    for s in seen
                ],
            )
        )
    return out


@router.get("/me/sent")
async def my_sent(request: Request, jwt: Jwt) -> list[SentMessage]:
    """What this user wrote and where it stands: sent, delivered, read. Never who else read it."""
    out = []
    for message in await store.sent(await _signed_in(request, jwt), org_uid=await site_org(request)):
        recipients = (
            [r.name or r.email or "?" for r in await inboxes.readers(message.inbox_uid)]
            if message.origin_kind == "user"
            else []
        )
        out.append(SentMessage(**message.model_dump(), recipients=recipients))
    return out


@router.delete("/me/sent/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_sent(uid: uuid.UUID, request: Request, jwt: Jwt) -> Response:
    """Their own copy only: the recipient keeps theirs."""
    if not await store.delete_sent(uid, await _signed_in(request, jwt)):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{uid}/seen", status_code=status.HTTP_204_NO_CONTENT)
async def message_seen(uid: uuid.UUID, request: Request, jwt: Jwt) -> Response:
    """A reader opened it: their sight is recorded and the sender's marks turn."""
    user_uid = await _signed_in(request, jwt)
    message = await _readable_message(uid, request, jwt)
    await store.mark_seen(uid, user_uid)
    await live.publish(message.inbox_uid, "changed", sender_uid=message.sender_user_uid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/messages/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def change_status(uid: uuid.UUID, change: StatusChange, request: Request, jwt: Jwt) -> Response:
    message = await _readable_message(uid, request, jwt)
    await store.set_status(uid, change.status)
    await live.publish(message.inbox_uid, "changed", sender_uid=message.sender_user_uid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/messages/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_message(uid: uuid.UUID, request: Request, jwt: Jwt) -> Response:
    message = await _readable_message(uid, request, jwt)
    await store.delete(uid)
    await live.publish(message.inbox_uid, "removed", sender_uid=message.sender_user_uid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{uid}/spam", status_code=status.HTTP_204_NO_CONTENT)
async def mark_spam(uid: uuid.UUID, request: Request, jwt: Jwt) -> Response:
    """Blocks its sender for this inbox and deletes it."""
    message = await _readable_message(uid, request, jwt)
    await store.mark_spam(uid)
    await live.publish(message.inbox_uid, "removed", sender_uid=message.sender_user_uid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{uid}/reply", status_code=status.HTTP_204_NO_CONTENT)
async def reply_to_message(uid: uuid.UUID, reply: Reply, request: Request, jwt: Jwt) -> Response:
    """Answers a signed-in sender in their own inbox, from the reader who answers."""
    await _readable_message(uid, request, jwt)
    who = await sender(request, jwt)
    try:
        await intake.reply(
            uid, reply.body, reader_uid=who.user_uid, reader_role=who.role, reader_name=who.name, site=who.site
        )
    except Refused as refused:
        raise HTTPException(refused.status, detail={"code": refused.code, "problems": []})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/messages/events")
async def message_events(request: Request, jwt: Jwt):
    """That an inbox this user reads changed, pushed as it happens (SSE).

    Only that, never what a message says: the page asks again through the endpoints that decide
    who reads what. An event is passed on only if the user reads that inbox right now
    (messaging.live.for_reader), so a reader added or removed while connected is served rightly."""
    user_uid = await _signed_in(request, jwt)

    async def stream():
        import redis.asyncio as aioredis
        from django.conf import settings

        from api import stopping

        client = aioredis.Redis(host=settings.REDIS_HOST, port=int(settings.REDIS_PORT))
        pubsub = client.pubsub()
        await pubsub.subscribe(live.CHANNEL)
        try:
            async for frame in relay(
                pubsub, lambda raw: live.for_reader(raw, user_uid), "inbox", request.is_disconnected, stopping.event()
            ):
                yield frame
        finally:
            await pubsub.unsubscribe(live.CHANNEL)
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # X-Accel-Buffering: nginx would otherwise hold the events back.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/me/inboxes")
async def my_inboxes(request: Request, jwt: Jwt) -> list[InboxSummary]:
    user_uid = await _signed_in(request, jwt)
    org = await site_org(request)
    read = [i for i in await inboxes.inboxes_read_by(user_uid) if _of_org(i, org)]
    unread = await store.unread_counts([i.uid for i in read], org_uid=org)
    unwanted = await store.unwanted_counts([i.uid for i in read], org_uid=org)
    summaries = []
    for inbox in read:
        me = next((r for r in await inboxes.readers(inbox.uid) if r.uid == user_uid), None)
        summaries.append(
            InboxSummary(
                inbox=inbox,
                unread=unread[inbox.uid],
                unwanted=unwanted[inbox.uid],
                with_body=bool(me and me.with_body),
                notify=me.notify if me else True,
                entry=await inboxes.entry_origin(inbox.uid) if inbox.kind == "entry" else None,
            )
        )
    return summaries


@router.patch("/me/inboxes/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def choose_notifications(uid: str, choice: ReaderPrefs, request: Request, jwt: Jwt) -> Response:
    user_uid = await _signed_in(request, jwt)
    try:
        await inboxes.set_reader_prefs(uid, user_uid, notify=choice.notify, with_body=choice.with_body)
    except LookupError:
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
