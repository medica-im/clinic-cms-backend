"""What the site keeps about a user besides their Google account.

The Google photo address is remembered so that other screens can show it, and written
only when it changed: the sign-in check runs on every page load. The site name starts
as the Google name and the user may change it; it is the name a message is signed with.
"""

import pytest

from api.user_profile import google_pictures, remember_google_picture, rename

pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.no_db]


@pytest.fixture
async def users(neo4j_graph):
    await neo4j_graph.cypher_query(
        """
        CREATE (:User {uid: 'u1', email: 'one@example.org', name: 'Marie Durand'})
        CREATE (:User {uid: 'u2', email: 'two@example.org', name: 'Paul Martin', googlePicture: 'https://g/2.jpg'})
        """
    )


async def test_the_google_photo_is_remembered_the_first_time(users):
    assert await remember_google_picture("u1", "https://g/1.jpg") is True

    assert await google_pictures(["u1"]) == {"u1": "https://g/1.jpg"}


async def test_the_same_address_is_not_written_again(users):
    await remember_google_picture("u1", "https://g/1.jpg")

    assert await remember_google_picture("u1", "https://g/1.jpg") is False


async def test_a_new_address_replaces_the_old_one(users):
    assert await remember_google_picture("u2", "https://g/2-new.jpg") is True

    assert await google_pictures(["u2"]) == {"u2": "https://g/2-new.jpg"}


@pytest.mark.parametrize("address", [None, ""])
async def test_no_address_in_the_token_keeps_the_one_already_known(users, address):
    assert await remember_google_picture("u2", address) is False

    assert await google_pictures(["u2"]) == {"u2": "https://g/2.jpg"}


async def test_the_photos_of_several_users_answer_only_for_those_who_have_one(users):
    assert await google_pictures(["u1", "u2", "ghost"]) == {"u2": "https://g/2.jpg"}


async def test_the_site_name_is_changed_for_that_user_only(users, neo4j_graph):
    await rename("u1", "Dr Marie Durand")

    rows, _ = await neo4j_graph.cypher_query("MATCH (u:User) RETURN u.uid, u.name ORDER BY u.uid")
    assert rows == [["u1", "Dr Marie Durand"], ["u2", "Paul Martin"]]


async def test_renaming_an_unknown_user_is_an_error(users):
    with pytest.raises(LookupError):
        await rename("ghost", "Nobody")
