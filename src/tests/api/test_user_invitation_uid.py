"""GET /api/v2/users/{uid} says which invitation the user signed in with.

At first sign-in a user is created with `invitee`, the uid of the invitation they used. A user
who already existed and joined this site later has no `invitee` for it, but the invitation was
redeemed by email. The graph ties an invitation to the user, not to an account, so the answer is
the user's `invitationUid`, and only when the link leads somewhere: the invitation still exists
and is for this site's organization.

A user is one person across every site, merged by email, so the invitation recorded may be
another site's; and an invitation can have been deleted since. Both read as no invitation. The
list does not carry it: it is for one user's page, and the stored value is not verified there.
"""

import uuid

import pytest
import pytest_asyncio
from neomodel import adb

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ENTRY_UID = uuid.uuid4().hex
OTHER_ENTRY_UID = uuid.uuid4().hex


@pytest.fixture(autouse=True)
def users_acl(transactional_db, roles):
    from access.models import AccessControl, Endpoint

    endpoint, _ = Endpoint.objects.get_or_create(name="users_v2")
    AccessControl.objects.get_or_create(
        endpoint=endpoint, role=roles["superuser"], defaults={"permissions": 15}
    )


@pytest_asyncio.fixture(autouse=True)
async def organization(neo4j_graph, site, transactional_db):
    from facility.models import Organization

    await adb.cypher_query(
        "CREATE (:Entry {uid: $a}), (:Entry {uid: $b})", {"a": ENTRY_UID, "b": OTHER_ENTRY_UID}
    )
    await Organization.objects.acreate(name="Test Org", site=site, neomodel_uid=ENTRY_UID)


@pytest_asyncio.fixture(autouse=True)
async def caller(organization, jwt_superuser):
    """The superuser making the requests: their role is read from the graph through their account."""
    uid = uuid.uuid4().hex
    await adb.cypher_query(
        """
        MATCH (e:Entry {uid: $entry})
        CREATE (u:User {uid: $uid, email: $uid + '@example.com'})
        CREATE (u)-[:HAS_ACCESS]->(:Access {uid: $uid + '-access', role: 'superuser', active: true})-[:ACCESS_TO]->(e)
        CREATE (u)-[:HAS_ACCOUNT]->(:Account {uid: $uid + '-account', sub: $sub})
        """,
        {"entry": ENTRY_UID, "uid": uid, "sub": jwt_superuser["sub"]},
    )


async def seed_user(invitee: str | None, email: str | None = None) -> str:
    """A user of this site's organization, who signed in with `invitee` (or with none recorded)."""
    uid = uuid.uuid4().hex
    await adb.cypher_query(
        """
        MATCH (e:Entry {uid: $entry})
        CREATE (u:User {uid: $uid, email: coalesce($email, $uid + '@example.com')})
        CREATE (u)-[:HAS_ACCESS]->(:Access {uid: $uid + '-access', role: 'staff', active: true})-[:ACCESS_TO]->(e)
        WITH u
        FOREACH (_ IN CASE WHEN $invitee IS NULL THEN [] ELSE [1] END | SET u.invitee = $invitee)
        """,
        {"entry": ENTRY_UID, "uid": uid, "invitee": invitee, "email": email},
    )
    return uid


async def seed_invitation(
    entry: str = ENTRY_UID, email: str | None = None, redeemed: bool = True
) -> str:
    uid = uuid.uuid4().hex
    await adb.cypher_query(
        """
        MATCH (e:Entry {uid: $entry})
        CREATE (i:Invitee {uid: $uid, email: coalesce($email, $uid + '@example.org'), role: 'staff'})-[:INVITED_TO]->(e)
        FOREACH (_ IN CASE WHEN $redeemed THEN [1] ELSE [] END | SET i.redeemedAt = 1)
        """,
        {"entry": entry, "uid": uid, "email": email, "redeemed": redeemed},
    )
    return uid


async def get_user(client, patch_jwt, jwt, uid):
    with patch_jwt(jwt):
        return await client.get(f"/api/v2/users/{uid}")


def invitation_of(response) -> str | None:
    return response.json()["invitationUid"]


async def test_it_gives_the_invitation_the_user_signed_in_with(versioned_client, patch_jwt, jwt_superuser):
    invitation = await seed_invitation()
    user = await seed_user(invitation)

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert response.status_code == 200
    assert invitation_of(response) == invitation


async def test_it_finds_the_invitation_of_a_user_who_joined_this_site_later(
    versioned_client, patch_jwt, jwt_superuser
):
    """Such a user has no `invitee` for this site: the invitation was matched by email at sign-in."""
    invitation = await seed_invitation(email="later@example.org")
    user = await seed_user(None, email="Later@example.org")

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert invitation_of(response) == invitation


async def test_it_does_not_take_an_unredeemed_invitation_for_the_users(
    versioned_client, patch_jwt, jwt_superuser
):
    """Nobody signed in with it: the user got access some other way."""
    await seed_invitation(email="pending@example.org", redeemed=False)
    user = await seed_user(None, email="pending@example.org")

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert invitation_of(response) is None


async def test_it_gives_none_for_a_user_with_no_invitation_at_all(versioned_client, patch_jwt, jwt_superuser):
    user = await seed_user(None)

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert response.status_code == 200
    assert invitation_of(response) is None


async def test_it_gives_none_when_the_invitation_was_deleted(versioned_client, patch_jwt, jwt_superuser):
    invitation = await seed_invitation()
    user = await seed_user(invitation)
    await adb.cypher_query("MATCH (i:Invitee {uid: $uid}) DETACH DELETE i", {"uid": invitation})

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert invitation_of(response) is None


async def test_it_gives_none_for_another_sites_invitation(versioned_client, patch_jwt, jwt_superuser):
    """The user is one person across sites; the invitation page of another site would be not found here."""
    invitation = await seed_invitation(OTHER_ENTRY_UID, email="elsewhere@example.org")
    user = await seed_user(invitation, email="elsewhere@example.org")

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert invitation_of(response) is None


async def test_it_gives_none_for_a_value_that_names_no_invitation(versioned_client, patch_jwt, jwt_superuser):
    user = await seed_user("not-an-invitation")

    response = await get_user(versioned_client, patch_jwt, jwt_superuser, user)

    assert invitation_of(response) is None


async def test_the_list_does_not_carry_it(versioned_client, patch_jwt, jwt_superuser):
    invitation = await seed_invitation()
    user = await seed_user(invitation)

    with patch_jwt(jwt_superuser):
        response = await versioned_client.get("/api/v2/users")

    listed = {u["uid"]: u for u in response.json()}[user]
    assert listed.get("invitationUid") is None
