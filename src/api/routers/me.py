"""A user's own picture and site name.

The picture is the user's, for internal screens; an entry's public avatar is a
different thing, and a user may offer their picture to an entry they OWN, never to one
they only created. The site name starts as the Google name and is the user's to change.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel

from accounts import pictures
from api import user_profile
from api.auth import JWT
from api.images import check_image, check_type
from api.neo4j_auth import get_neo4j_user
from api.routers.avatar import store_entry_avatar
from api.utils import clear_cache
from messaging import inboxes
from messaging.text import clean_name

router = APIRouter()

Auth = Annotated[dict, Depends(JWT)]
MAX_NAME = 100


class MyPicture(BaseModel):
    # What the user uploaded, if anything; wins wherever a picture is shown.
    uploaded: dict[str, str] | None
    # The address of their Google photo, which stands in when nothing was uploaded.
    google: str | None


class NameChange(BaseModel):
    name: str


async def _uid(jwt: dict) -> str:
    user = await get_neo4j_user(jwt)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return user.uid


async def _mine(uid: str, jwt: dict) -> MyPicture:
    google = jwt.get("picture") or (await user_profile.google_pictures([uid])).get(uid)
    return MyPicture(uploaded=await pictures.uploaded(uid), google=google)


@router.get("/users/me/picture")
async def get_my_picture(jwt: Auth) -> MyPicture:
    return await _mine(await _uid(jwt), jwt)


@router.put("/users/me/picture")
async def put_my_picture(jwt: Auth, file: UploadFile = File(...)) -> MyPicture:
    uid = await _uid(jwt)
    check_type(file.content_type)
    contents = await file.read()
    check_image(contents)
    await pictures.save_uploaded(uid, contents, file.filename)
    return await _mine(uid, jwt)


@router.delete("/users/me/picture", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_picture(jwt: Auth) -> Response:
    await pictures.delete_uploaded(await _uid(jwt))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/users/me")
async def change_my_name(change: NameChange, jwt: Auth) -> NameChange:
    uid = await _uid(jwt)
    name = clean_name(change.name)
    if not name or len(name) > MAX_NAME:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="name")
    try:
        await user_profile.rename(uid, name)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return NameChange(name=name)


@router.post("/entries/{entry_uid}/avatar/from-my-picture")
async def use_my_picture_for_entry(entry_uid: str, request: Request, jwt: Auth) -> MyPicture:
    uid = await _uid(jwt)
    if not await inboxes.is_owner(entry_uid, uid):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    original = await pictures.uploaded_original(uid)
    if original is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="no_picture")
    contents, filename = original
    await store_entry_avatar(entry_uid, contents, filename, "image/jpeg")
    await clear_cache("v2:entries", request)
    return await _mine(uid, jwt)
