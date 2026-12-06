"""Creating a directory: the Neo4j node and the Postgres rows, together or not at all.

See tests/api/test_create_directory.py.
"""
import uuid

from asgiref.sync import sync_to_async
from django.db import transaction

from api.graph import read, write

NODE_EXISTS = """
MATCH (d:Directory {name: $name}) RETURN count(d) AS n
"""

ENTRY_EXISTS = """
MATCH (e:Entry {uid: $uid}) RETURN count(e) AS n
"""

CREATE_NODE = """
CREATE (d:Directory {uid: $uid, name: $name})
SET d.title = $title
WITH d
MATCH (e:Entry {uid: $owner})
MERGE (d)-[:OWNED_BY]->(e)
"""

DELETE_NODE = """
MATCH (d:Directory {uid: $uid}) DETACH DELETE d
"""


class DirectoryExists(Exception):
    """The name is taken, in Postgres or in the graph."""


class OwnerNotFound(Exception):
    """No owner given, and none to default to; or the one given is not in the graph."""


def default_card_address(site) -> str:
    """What the site's cards were drawn with before it was a setting: the address on a CPTS site."""
    from facility.models import Organization

    on_cpts = Organization.objects.filter(site=site, active=True, category__name="cpts").exists()
    return "address" if on_cpts else "link"


def _site_owner(site) -> str | None:
    """The entry (hex uid) of the site's active organization."""
    from facility.models import Organization

    uid = (
        Organization.objects.filter(site=site, active=True, neomodel_uid__isnull=False)
        .values_list("neomodel_uid", flat=True)
        .first()
    )
    return uid.hex if uid else None


def _rows(site, uid, fields: dict, card_address: str):
    from directory.models import Directory, InputField, Setting

    with transaction.atomic():
        directory = Directory.objects.create(site=site, uid=uuid.UUID(uid), **fields)
        Setting.objects.create(directory=directory, card_address=card_address)
        InputField.objects.create(directory=directory)
    return directory


async def create_directory(
    site,
    name: str,
    display_name: str,
    *,
    presentation: str = "",
    owner_uid: str | None = None,
    card_address: str | None = None,
    title: str | None = None,
    slug: str | None = None,
    postal_codes: list[str] | None = None,
):
    """The directory `name` on `site`, owned by `owner_uid` (hex) or the site's organization.

    Raises DirectoryExists or OwnerNotFound before writing anything."""
    from directory.models import Directory

    if await Directory.objects.filter(name=name).aexists() or (await read(NODE_EXISTS, name=name))[0]["n"]:
        raise DirectoryExists(name)
    owner = owner_uid or await sync_to_async(_site_owner)(site)
    if not owner or not (await read(ENTRY_EXISTS, uid=owner))[0]["n"]:
        raise OwnerNotFound(owner or f"no organization with an entry on {site.domain}")
    card_address = card_address or await sync_to_async(default_card_address)(site)

    uid = uuid.uuid4().hex
    await write(CREATE_NODE, uid=uid, name=name, title=title, owner=owner)
    fields = {
        "name": name,
        "display_name": display_name,
        "presentation": presentation,
        "slug": slug,
        "postal_codes": postal_codes,
    }
    try:
        return await sync_to_async(_rows)(site, uid, fields, card_address)
    except BaseException:
        await write(DELETE_NODE, uid=uid)
        raise
