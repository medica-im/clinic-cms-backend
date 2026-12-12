"""The picture a user keeps for themselves (accounts.UserPicture)."""
from asgiref.sync import sync_to_async
from django.core.files.base import ContentFile
from easy_thumbnails.files import get_thumbnailer

from accounts.models import UserPicture
from api.images import stored_name


def _urls(row: UserPicture) -> dict[str, str]:
    return {"sm": row.image["avatar_sm"].url, "lg": row.image["avatar_lg"].url}


def _remove_files(row: UserPicture) -> None:
    get_thumbnailer(row.image).delete_thumbnails()
    row.image.delete(save=False)


@sync_to_async
def save_uploaded(user_uid: str, contents: bytes, filename: str | None) -> None:
    """Keeps this one picture for the user: the previous file and its thumbnails go."""
    row = UserPicture.objects.filter(user_uid=user_uid).first()
    if row is not None:
        _remove_files(row)
    else:
        row = UserPicture(user_uid=user_uid)
    row.image.save(stored_name(user_uid, filename), ContentFile(contents), save=False)
    row.save()


@sync_to_async
def delete_uploaded(user_uid: str) -> None:
    row = UserPicture.objects.filter(user_uid=user_uid).first()
    if row is not None:
        _remove_files(row)
        row.delete()


@sync_to_async
def uploaded_for(user_uids: list[str]) -> dict[str, dict[str, str]]:
    """The pictures of those among `user_uids` who have one."""
    return {row.user_uid: _urls(row) for row in UserPicture.objects.filter(user_uid__in=user_uids)}


async def uploaded(user_uid: str) -> dict[str, str] | None:
    return (await uploaded_for([user_uid])).get(user_uid)


@sync_to_async
def uploaded_original(user_uid: str) -> tuple[bytes, str] | None:
    """The file as it was uploaded, to use the same picture somewhere else."""
    row = UserPicture.objects.filter(user_uid=user_uid).first()
    if row is None:
        return None
    with row.image.open("rb") as handle:
        return handle.read(), row.image.name.rsplit("/", 1)[-1]
