import logging
from typing import Annotated
from io import BytesIO
from uuid import uuid4
from fastapi import APIRouter, status, Request, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from PIL import Image
from asgiref.sync import sync_to_async
from django.core.files.uploadedfile import InMemoryUploadedFile
from api.auth import authorize_api, JWT
from api.images import check_image, check_type, stored_name
from addressbook.models import Contact
from directory.models.agraph import Entry as AgraphEntry
from api.utils import clear_cache
from directory.utils import async_get_avatar_url

logger = logging.getLogger(__name__)

router = APIRouter()

AVATAR_ACCESS_LEVELS = ("anonymous", "staff", "administrator")


async def store_entry_avatar(
    uid: str, contents: bytes, filename: str | None, content_type: str | None, access: str | None = None
) -> None:
    """Makes this the entry's one picture: the previous file and its thumbnails go."""
    # Get or create Contact for this entry
    contact, _ = await Contact.objects.aget_or_create(neomodel_uid=uid)

    # Delete old image and its thumbnails if exists
    if contact.profile_image:
        try:
            from easy_thumbnails.files import get_thumbnailer
            thumbnailer = await sync_to_async(get_thumbnailer)(contact.profile_image)
            await sync_to_async(thumbnailer.delete_thumbnails)()
        except Exception as e:
            logger.warning(f"Could not delete old thumbnails: {e}")
        await sync_to_async(contact.profile_image.delete)(save=False)

    stored = stored_name(uid, filename)

    django_file = InMemoryUploadedFile(
        file=BytesIO(contents),
        field_name="profile_image",
        name=stored,
        content_type=content_type,
        size=len(contents),
        charset=None,
    )
    contact.profile_image = django_file
    if access in AVATAR_ACCESS_LEVELS:
        contact.avatar_access = access
    await contact.asave()


@router.put(
    "/entries/{uid}/avatar",
    status_code=status.HTTP_200_OK,
)
async def upload_avatar(
    uid: str,
    request: Request,
    jwt: Annotated[dict, Depends(JWT)],
    file: UploadFile = File(...),
    access: str = Form('anonymous'),
):
    # Lookup entry and authorize
    try:
        entry_node = await AgraphEntry.nodes.get(uid=uid)
    except AgraphEntry.DoesNotExist:
        raise HTTPException(status_code=404, detail="Entry not found")
    users = await entry_node.owner.all() or await entry_node.creator.all()
    await authorize_api("entries_v2", request, jwt, users)

    check_type(file.content_type)
    contents = await file.read()
    check_image(contents)

    await store_entry_avatar(uid, contents, file.filename, file.content_type, access)

    # Return updated avatar URLs
    await clear_cache("v2:entries", request)
    avatar = await async_get_avatar_url(entry=entry_node)
    return {"avatar": avatar}


class AvatarAccessPatch(BaseModel):
    access: str


@router.patch(
    "/entries/{uid}/avatar/access",
    status_code=status.HTTP_200_OK,
)
async def patch_avatar_access(
    uid: str,
    payload: AvatarAccessPatch,
    request: Request,
    jwt: Annotated[dict, Depends(JWT)],
):
    """Set the minimum role required to see this entry's avatar."""
    if payload.access not in AVATAR_ACCESS_LEVELS:
        raise HTTPException(
            status_code=422,
            detail=f"access must be one of {', '.join(AVATAR_ACCESS_LEVELS)}",
        )
    try:
        entry_node = await AgraphEntry.nodes.get(uid=uid)
    except AgraphEntry.DoesNotExist:
        raise HTTPException(status_code=404, detail="Entry not found")
    users = await entry_node.owner.all() or await entry_node.creator.all()
    await authorize_api("entries_v2", request, jwt, users)

    try:
        contact = await Contact.objects.aget(neomodel_uid=uid)
    except Contact.DoesNotExist:
        raise HTTPException(status_code=404, detail="Contact not found")

    contact.avatar_access = payload.access
    await contact.asave()

    await clear_cache("v2:entries", request)
    avatar = await async_get_avatar_url(entry=entry_node)
    return {"avatar": avatar}


@router.delete(
    "/entries/{uid}/avatar",
    status_code=status.HTTP_200_OK,
)
async def delete_avatar(
    uid: str,
    request: Request,
    jwt: Annotated[dict, Depends(JWT)],
):
    # Lookup entry and authorize
    try:
        entry_node = await AgraphEntry.nodes.get(uid=uid)
    except AgraphEntry.DoesNotExist:
        raise HTTPException(status_code=404, detail="Entry not found")
    users = await entry_node.owner.all() or await entry_node.creator.all()
    await authorize_api("entries_v2", request, jwt, users)

    try:
        contact = await Contact.objects.aget(neomodel_uid=uid)
    except Contact.DoesNotExist:
        raise HTTPException(status_code=404, detail="Contact not found")

    if contact.profile_image:
        try:
            from easy_thumbnails.files import get_thumbnailer
            thumbnailer = await sync_to_async(get_thumbnailer)(contact.profile_image)
            await sync_to_async(thumbnailer.delete_thumbnails)()
        except Exception as e:
            logger.warning(f"Could not delete thumbnails: {e}")
        await sync_to_async(contact.profile_image.delete)(save=False)
        contact.profile_image = None
        await contact.asave()

    await clear_cache("v2:entries", request)
    return {"avatar": None}
