from typing import Annotated

from django.core.exceptions import ObjectDoesNotExist
from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.auth import check_cookie_jwt
from api.neo4j_auth import get_neo4j_role, normalize_neo4j_role
from api.serializers.allentries import may_list, resolve_directory
from api.types.directory import Directory as DirectoryOut, DirectoryInputField, DirectorySetting
from directory.models import Directory
from directory.facet_selectors import facet_selectors_of
from directory.title import title_of

router = APIRouter()


def _related(directory, name: str):
    """A one-to-one row the directory may not have: none, not an error."""
    try:
        return getattr(directory, name)
    except ObjectDoesNotExist:
        return None


@router.get("/directory", response_model=DirectoryOut)
async def get_directory(
    request: Request,
    jwt: Annotated[dict | None, Depends(check_cookie_jwt)],
    directory: str | None = None,
):
    """The directory and its settings: the site's own, or a sibling named by `directory`.

    The site's own is public. A sibling is served under the rule that lists its
    entries (resolve_directory, may_list), so a reserved one is closed to roles
    below its minimum."""
    try:
        chosen, minimum_role = await resolve_directory(request, directory)
    except Directory.DoesNotExist:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory not found")
    if minimum_role != "anonymous":
        role = normalize_neo4j_role(await get_neo4j_role(jwt, chosen.site) or "anonymous")
        if not may_list(role, minimum_role):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This directory is reserved")
    row = await Directory.objects.select_related("inputfield", "setting").aget(pk=chosen.pk)
    input_field = _related(row, "inputfield")
    setting = _related(row, "setting")
    return DirectoryOut(
        name=row.name,
        display_name=row.display_name,
        title=await title_of(row.name),
        presentation=row.presentation,
        slug=row.slug,
        postal_codes=row.postal_codes,
        inputField=DirectoryInputField.model_validate(input_field, from_attributes=True) if input_field else None,
        setting=DirectorySetting(
            sort_category_display=setting.get_sort_category_display(),
            display_facility_organization=setting.display_facility_organization,
            display_association=setting.display_association,
            card_address=setting.card_address,
            list_navigation=setting.list_navigation,
            card_name_and_label=setting.card_name_and_label,
            type_slug=setting.type_slug,
            path=setting.path,
        ) if setting else None,
        department_default=row.department_default,
        commune_default=row.commune_default,
        facet_selectors=await facet_selectors_of(row.name),
    )
