"""What the site keeps about a user besides their Google account, in Neo4j."""
from api.graph import read, write

REMEMBER_GOOGLE_PICTURE = """
MATCH (u:User {uid: $uid})
WHERE u.googlePicture IS NULL OR u.googlePicture <> $picture
SET u.googlePicture = $picture
RETURN count(u) AS changed
"""

GOOGLE_PICTURES = """
MATCH (u:User)
WHERE u.uid IN $uids AND u.googlePicture IS NOT NULL
RETURN u.uid AS uid, u.googlePicture AS picture
"""

RENAME = """
MATCH (u:User {uid: $uid})
SET u.name = $name
RETURN count(u) AS found
"""


async def remember_google_picture(user_uid: str, picture: str | None) -> bool:
    """Keeps the Google photo address so other screens can show it. Written only when it
    changed, since the sign-in check runs on every page load; no address keeps the one known."""
    if not picture:
        return False
    rows = await write(REMEMBER_GOOGLE_PICTURE, uid=user_uid, picture=picture)
    return bool(rows and rows[0]["changed"])


async def google_pictures(user_uids: list[str]) -> dict[str, str]:
    rows = await read(GOOGLE_PICTURES, uids=list(user_uids))
    return {row["uid"]: row["picture"] for row in rows}


async def rename(user_uid: str, name: str) -> None:
    """The name this site knows the user by. LookupError: no such user."""
    rows = await write(RENAME, uid=user_uid, name=name)
    if not rows or not rows[0]["found"]:
        raise LookupError(user_uid)


async def pictures_for(user_uids: list[str]) -> dict[str, dict[str, str]]:
    """The picture to show for each of these users who has one: what they uploaded, else
    their Google photo (a single size, so both are that address)."""
    from accounts import pictures

    if not user_uids:
        return {}
    shown = {uid: {"sm": url, "lg": url} for uid, url in (await google_pictures(user_uids)).items()}
    shown.update(await pictures.uploaded_for(user_uids))
    return shown
