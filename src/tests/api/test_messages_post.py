"""POST /api/v2/messages: what a sender's browser is answered.

A delivered message, a dropped one and a quarantined one get the same 202, so
the answer never tells a robot which it was. A refusal the sender can act on
carries a code and, for a contact to correct, each problem with the field it
belongs to and any suggested correction.
"""

from unittest.mock import AsyncMock, patch

import pytest

from api.routers.messages import Sender
from messaging import intake
from messaging.contact import Problem
from messaging.intake import Refused

pytestmark = pytest.mark.asyncio

BODY = {
    "inbox_uid": "i1",
    "email": "jean@example.org",
    "body": "Bonjour",
    "altcha": "solved",
    "elapsed_ms": 8000,
}


@pytest.fixture
def caller():
    signed_out = Sender(role=None, user_uid=None, name=None, site="msp.example", org="org")
    with patch("api.routers.messages.sender", AsyncMock(return_value=signed_out)) as found:
        yield found


@pytest.mark.parametrize("outcome", ["a-uid", None])
async def test_a_stored_or_dropped_message_gets_the_same_202(versioned_client, caller, outcome):
    with patch.object(intake, "receive", AsyncMock(return_value=outcome)):
        response = await versioned_client.post("/api/v2/messages", json=BODY)

    assert (response.status_code, response.json()) == (202, {"accepted": True})


async def test_the_sender_is_identified_and_located(versioned_client, caller):
    caller.return_value = Sender(role="staff", user_uid="u1", name="Marie Durand", site="msp.example", org="org")
    with patch.object(intake, "receive", AsyncMock(return_value=None)) as receive:
        await versioned_client.post("/api/v2/messages", json=BODY)

    (submission,), kwargs = receive.call_args
    assert submission.inbox_uid == "i1"
    assert kwargs == {
        "ip": "127.0.0.1",
        "user_uid": "u1",
        "role": "staff",
        "user_name": "Marie Durand",
        "site": "msp.example",
        "org": "org",
    }


@pytest.mark.parametrize(
    "refusal, status",
    [(Refused(404, "inbox_closed"), 404), (Refused(403, "audience"), 403), (Refused(429, "rate_limited"), 429)],
)
async def test_a_refusal_is_its_status_and_code(versioned_client, caller, refusal, status):
    with patch.object(intake, "receive", AsyncMock(side_effect=refusal)):
        response = await versioned_client.post("/api/v2/messages", json=BODY)

    assert (response.status_code, response.json()) == (status, {"detail": {"code": refusal.code, "problems": []}})


async def test_a_contact_to_correct_lists_each_problem(versioned_client, caller):
    refusal = Refused(422, "contact", [Problem("email", "did_you_mean", "jean@gmail.com"), Problem("phone", "invalid")])
    with patch.object(intake, "receive", AsyncMock(side_effect=refusal)):
        response = await versioned_client.post("/api/v2/messages", json=BODY)

    assert response.status_code == 422
    assert response.json()["detail"] == {
        "code": "contact",
        "problems": [
            {"field": "email", "code": "did_you_mean", "suggestion": "jean@gmail.com"},
            {"field": "phone", "code": "invalid", "suggestion": None},
        ],
    }
