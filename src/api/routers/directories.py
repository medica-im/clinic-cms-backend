import logging
from typing import Annotated
from fastapi import APIRouter, Request, Depends, HTTPException, status
from neomodel import adb
from api.types.directory import (
    AvailableDirectory,
    DirectoryOwner,
    DirectorySettings,
    DirectorySettingsUpdate,
    OfferedEffectorType,
    OfferedEffectorTypePost,
)
from api.serializers.directories import get_available_directories
from django.core.cache import cache
from api.serializers.allentries import directory_access_key
from api.utils import clear_cache, get_site_from_request
from api.neo4j_auth import get_neo4j_role
from api.auth import JWT
from directory.offered_types import offer, withdraw, withdraw_all
from directory.facet_selectors import facet_selectors, set_facet_selectors
from directory.title import set_title, titles

logger = logging.getLogger(__name__)

router = APIRouter()

# Hard-coded rather than AccessControl rows, like the clone router: a row
# widening these is one careless edit away, a frozenset is not.
# Whether the organization's entry is listed: superusers only.
OWNER_SWITCH_ROLES = frozenset({"superuser"})
# The types a directory offers (directory/offered_types.py), and the page that
# shows both settings: administrators too.
OFFERED_TYPES_ROLES = frozenset({"superuser", "administrator"})

DIRECTORIES_QUERY = """
MATCH (d:Directory) WHERE d.name IN $names
OPTIONAL MATCH (d)-[:OWNED_BY]->(o:Entry)
OPTIONAL MATCH (o)-[:HAS_EFFECTOR]->(ef:Effector)
WITH d, head(collect({uid: o.uid, label: ef.name_fr})) AS owner
OPTIONAL MATCH (d)-[:OFFERS_EFFECTOR_TYPE]->(t:EffectorType)
WITH d, owner, t ORDER BY t.name_fr
WITH d, owner, [x IN collect({uid: t.uid, label: t.name_fr}) WHERE x.uid IS NOT NULL] AS types
RETURN d.uid, d.name, coalesce(d.list_owner_entry, true), owner, types, coalesce(d.minimum_role, 'anonymous'),
       coalesce(d.quality_box, 'off')
ORDER BY d.name
"""

SET_DIRECTORY = """
MATCH (d:Directory {uid: $uid}) WHERE d.name IN $names
SET d.list_owner_entry = CASE WHEN $listed IS NULL THEN d.list_owner_entry ELSE $listed END,
    d.minimum_role = CASE WHEN $role IS NULL THEN d.minimum_role ELSE $role END,
    d.quality_box = CASE WHEN $box IS NULL THEN d.quality_box ELSE $box END
RETURN d.name
"""

# The directories that can reach this one as a sibling: same owner.
SIBLINGS = """
MATCH (d:Directory {name: $name})-[:OWNED_BY]->(:Entry)<-[:OWNED_BY]-(s:Directory)
RETURN DISTINCT s.name
"""

SITE_DIRECTORY = """
MATCH (d:Directory {uid: $uid}) WHERE d.name IN $names
RETURN d.name
"""


@router.get("/directories/available")
async def available_directories(request: Request, jwt: Annotated[dict, Depends(JWT)]) -> list[AvailableDirectory]:
    site = await get_site_from_request(request)
    role = await get_neo4j_role(jwt, site) if jwt else None
    if role not in ("administrator", "superuser"):
        raise HTTPException(status_code=403, detail="Only administrators and superusers can list directories")
    return await get_available_directories(request)


def _require(roles: frozenset[str], *, with_role: bool = False):
    async def dependency(request: Request, jwt: Annotated[dict, Depends(JWT)]):
        site = await get_site_from_request(request)
        role = await get_neo4j_role(jwt, site) if jwt else None
        if role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
        return (site, role) if with_role else site
    return dependency


require_superuser = _require(OWNER_SWITCH_ROLES)
require_types_editor = _require(OFFERED_TYPES_ROLES)
# For the one request that serves both: the display settings are the types
# editors', the two switches inside it stay the superusers'.
require_settings_editor = _require(OFFERED_TYPES_ROLES, with_role=True)


async def _site_directories(site) -> dict[str, str]:
    """This site's directories, name -> display name (Django Directory.site)."""
    from directory.models import Directory
    return {d.name: d.display_name async for d in Directory.objects.filter(site=site)}


async def _main_name(site) -> str | None:
    """The site's own directory, when it has one that can be told apart."""
    from directory.models import Directory
    from directory.utils import async_get_directory_for_site
    try:
        return (await async_get_directory_for_site(site)).name
    except (Directory.DoesNotExist, Directory.MultipleObjectsReturned):
        return None


async def _card_display(names) -> dict[str, dict]:
    """name -> its display settings; a directory with no Setting row is not in it, so DirectorySettings' defaults apply."""
    from directory.models import Setting
    rows = Setting.objects.filter(directory__name__in=list(names)).values_list(
        "directory__name", "card_address", "list_navigation", "card_name_and_label")
    return {
        name: {"card_address": card_address, "list_navigation": navigation, "card_name_and_label": both}
        async for name, card_address, navigation, both in rows
    }


async def _settings(names: dict[str, str], site) -> list[DirectorySettings]:
    main = await _main_name(site)
    display = await _card_display(names)
    titled = await titles(names)
    selectors = await facet_selectors(names)
    rows, _ = await adb.cypher_query(DIRECTORIES_QUERY, {"names": list(names)}, resolve_objects=False)
    return [
        DirectorySettings(
            uid=uid,
            name=name,
            display_name=names.get(name),
            title=titled.get(name),
            owner=DirectoryOwner(**owner) if owner and owner.get("uid") else None,
            list_owner_entry=listed,
            effector_types=[OfferedEffectorType(**t) for t in types],
            main=name == main,
            minimum_role=minimum_role,
            quality_box=quality_box,
            facet_selectors=selectors.get(name, []),
            **display.get(name, {}),
        )
        for uid, name, listed, owner, types, minimum_role, quality_box in rows
    ]


async def _one_of_this_site(uid: str, site) -> tuple[str, dict[str, str]]:
    """The directory's name, when it is one of this site's; 404 otherwise."""
    names = await _site_directories(site)
    rows, _ = await adb.cypher_query(SITE_DIRECTORY, {"uid": uid, "names": list(names)}, resolve_objects=False)
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return rows[0][0], names


async def _settings_of(name: str, names: dict[str, str], site) -> DirectorySettings:
    return (await _settings({name: names[name]}, site))[0]


@router.get("/directories")
async def directories(site: Annotated[object, Depends(require_types_editor)]) -> list[DirectorySettings]:
    return await _settings(await _site_directories(site), site)


@router.patch("/directories/{uid}")
async def update_directory(
    uid: str,
    body: DirectorySettingsUpdate,
    caller: Annotated[tuple, Depends(require_settings_editor)],
) -> DirectorySettings:
    site, role = caller
    # The whole request is refused, not just its superuser part: a 200 for a
    # request only partly carried out would hide the half that was dropped.
    if role not in OWNER_SWITCH_ROLES and (
        body.list_owner_entry is not None or body.minimum_role is not None or body.quality_box is not None
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
    name, names = await _one_of_this_site(uid, site)
    if body.minimum_role is not None and name == await _main_name(site):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A site's own directory is always public",
        )
    await adb.cypher_query(
        SET_DIRECTORY,
        {"uid": uid, "names": list(names), "listed": body.list_owner_entry, "role": body.minimum_role, "box": body.quality_box},
        resolve_objects=False,
    )
    if body.list_owner_entry is not None:
        # Both lists filter on the switch; site= always, see clear_cache.
        await clear_cache("v2:entries", site=site)
        await clear_cache("v2:public/facilities", site=site)
    if body.minimum_role is not None:
        rows, _ = await adb.cypher_query(SIBLINGS, {"name": name}, resolve_objects=False)
        cache.delete_many([directory_access_key(own, name) for own in {name, *(r[0] for r in rows)}])
    display = {
        field: value
        for field, value in (
            ("card_address", body.card_address),
            ("list_navigation", body.list_navigation),
            ("card_name_and_label", body.card_name_and_label),
        )
        if value is not None
    }
    if display:
        from directory.models import Directory, Setting
        # The row may be missing on a directory made in Neo4j first.
        await Setting.objects.aupdate_or_create(directory=await Directory.objects.aget(name=name), defaults=display)
    if "title" in body.model_fields_set:
        await set_title(name, (body.title or "").strip() or None)
    if body.facet_selectors is not None:
        await set_facet_selectors(name, body.facet_selectors)
    return await _settings_of(name, names, site)


# One type at a time, never "replace with this set": two administrators
# editing at once would otherwise overwrite each other.

@router.post("/directories/{uid}/effector-types")
async def offer_effector_type(
    uid: str,
    body: OfferedEffectorTypePost,
    site: Annotated[object, Depends(require_types_editor)],
) -> DirectorySettings:
    name, names = await _one_of_this_site(uid, site)
    if not await offer(name, body.effector_type):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown effector type")
    return await _settings_of(name, names, site)


@router.delete("/directories/{uid}/effector-types/{type_uid}")
async def withdraw_effector_type(
    uid: str,
    type_uid: str,
    site: Annotated[object, Depends(require_types_editor)],
) -> DirectorySettings:
    name, names = await _one_of_this_site(uid, site)
    await withdraw(name, type_uid)
    return await _settings_of(name, names, site)


@router.delete("/directories/{uid}/effector-types")
async def withdraw_all_effector_types(
    uid: str,
    site: Annotated[object, Depends(require_types_editor)],
) -> DirectorySettings:
    """Back to the default: every type offered."""
    name, names = await _one_of_this_site(uid, site)
    await withdraw_all(name)
    return await _settings_of(name, names, site)
