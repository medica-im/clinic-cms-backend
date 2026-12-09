"""A form that sends mail or creates a member is open to bots unless it asks for proof of work first.

The proof is an ALTCHA challenge: signed by the server, solved by the visitor's
browser, then checked here. `altcha.verify_solution` checks the signature, the
expiry and the solution, but nothing stops one solved payload being sent a
thousand times, so a payload is accepted once: its challenge signature (unique,
it covers a random nonce and salt) is remembered in the cache until the
challenge would have expired anyway.

The check lives in `api.altcha`, not in a router, so the contact form can call
it in-process.
"""
import uuid

import pytest
from altcha import Challenge, Payload, create_challenge, solve_challenge
from django.core.exceptions import ImproperlyConfigured
from fastapi import FastAPI
from fastapi.testclient import TestClient

pytestmark = pytest.mark.no_db

SECRET = "test-secret"


@pytest.fixture(autouse=True)
def altcha_settings(settings):
    settings.ALTCHA_HMAC_SECRET = SECRET
    settings.ALTCHA_COST = 50
    settings.ALTCHA_TTL_SECONDS = 600
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": uuid.uuid4().hex}
    }


def solved(challenge: dict) -> str:
    """What the widget posts: the challenge and the counter its browser found, base64 encoded."""
    challenge = Challenge.from_dict(challenge)
    solution = solve_challenge(challenge)
    assert solution is not None
    return Payload(challenge, solution).to_base64()


def issued_and_solved() -> str:
    from api.altcha import new_challenge

    return solved(new_challenge())


class TestTheChallenge:
    def test_it_is_signed_so_the_visitor_cannot_choose_an_easier_one(self):
        from api.altcha import new_challenge

        assert new_challenge()["signature"]

    def test_it_expires(self):
        import time

        from api.altcha import new_challenge

        expires_at = new_challenge()["parameters"]["expiresAt"]

        assert time.time() < expires_at <= time.time() + 600

    def test_two_visitors_never_get_the_same_challenge(self):
        from api.altcha import new_challenge

        assert new_challenge()["signature"] != new_challenge()["signature"]

    def test_its_cost_comes_from_the_settings(self, settings):
        from api.altcha import new_challenge

        settings.ALTCHA_COST = 123

        assert new_challenge()["parameters"]["cost"] == 123


class TestVerifyingASolution:
    def test_a_solved_challenge_is_accepted(self):
        from api.altcha import verify

        assert verify(issued_and_solved()) is True

    def test_the_same_solution_is_accepted_only_once(self):
        from api.altcha import verify

        payload = issued_and_solved()

        assert [verify(payload), verify(payload)] == [True, False]

    def test_a_wrong_answer_does_not_use_up_the_challenge(self):
        """Only an accepted solution is remembered: a visitor whose first attempt was garbled can still solve it."""
        from api.altcha import new_challenge, verify

        challenge = Challenge.from_dict(new_challenge())
        right = solve_challenge(challenge)
        wrong = Payload(challenge, type(right)(counter=right.counter + 1, derived_key=right.derived_key))

        assert verify(wrong.to_base64()) is False
        assert verify(Payload(challenge, right).to_base64()) is True

    def test_a_challenge_made_cheaper_after_signing_is_rejected(self):
        """The signature covers the cost: lowering it by hand is what a bot would try."""
        from api.altcha import new_challenge, verify

        challenge = new_challenge()
        challenge["parameters"]["cost"] = 1
        payload = solved(challenge)

        assert verify(payload) is False

    def test_an_expired_challenge_is_rejected(self, settings):
        from api.altcha import verify

        settings.ALTCHA_TTL_SECONDS = -1

        assert verify(issued_and_solved()) is False

    def test_a_challenge_signed_with_another_secret_is_rejected(self):
        from api.altcha import verify

        foreign = create_challenge("PBKDF2/SHA-256", 50, hmac_secret="someone-else's-secret")

        assert verify(solved(foreign.to_dict())) is False

    def test_an_unsigned_challenge_is_rejected(self):
        from api.altcha import verify

        unsigned = create_challenge("PBKDF2/SHA-256", 50)

        assert verify(solved(unsigned.to_dict())) is False

    @pytest.mark.parametrize("garbage", ["", "not base64 at all", "e30=", "bnVsbA==", None, 42])
    def test_garbage_is_rejected_without_an_error(self, garbage):
        from api.altcha import verify

        assert verify(garbage) is False


class TestWithoutASecret:
    """A missing secret must fail loudly, never let everyone through (or lock a secretless site out unnoticed)."""

    def test_no_challenge_is_issued(self, settings):
        from api.altcha import new_challenge

        settings.ALTCHA_HMAC_SECRET = ""

        with pytest.raises(ImproperlyConfigured):
            new_challenge()

    def test_nothing_is_verified(self, settings):
        from api.altcha import verify

        payload = issued_and_solved()
        settings.ALTCHA_HMAC_SECRET = ""

        with pytest.raises(ImproperlyConfigured):
            verify(payload)


@pytest.fixture
def client():
    from api.routers import altcha

    app = FastAPI()
    app.include_router(altcha.router)
    return TestClient(app)


class TestAsEndpoints:
    def test_the_challenge_is_never_cached(self, client):
        """A cached challenge would be handed to every visitor and could be solved once, then reused for a day."""
        response = client.get("/altcha/challenge")

        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]

    def test_the_challenge_is_what_the_widget_expects(self, client):
        body = client.get("/altcha/challenge").json()

        assert set(body) == {"parameters", "signature"}

    def test_a_solved_challenge_verifies_once(self, client):
        payload = solved(client.get("/altcha/challenge").json())

        first = client.post("/altcha/verify", json={"payload": payload})
        second = client.post("/altcha/verify", json={"payload": payload})

        assert [first.json(), second.json()] == [{"verified": True}, {"verified": False}]

    def test_garbage_does_not_verify(self, client):
        response = client.post("/altcha/verify", json={"payload": "garbage"})

        assert response.status_code == 200
        assert response.json() == {"verified": False}
