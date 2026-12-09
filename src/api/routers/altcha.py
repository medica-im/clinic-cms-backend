from fastapi import APIRouter, Response
from pydantic import BaseModel

from api import altcha

router = APIRouter()


class VerifyIn(BaseModel):
    payload: str


class VerifyOut(BaseModel):
    verified: bool


@router.get("/altcha/challenge")
def challenge(response: Response) -> dict:
    """A signed proof-of-work challenge for the ALTCHA widget.

    Anonymous, and never cached: a cached challenge would go to every visitor,
    and be solved once and reused until it expired.
    """
    response.headers["Cache-Control"] = "no-store"
    return altcha.new_challenge()


@router.post("/altcha/verify")
def verify(body: VerifyIn) -> VerifyOut:
    """Whether `payload` is a solved challenge of ours not seen before; a payload verifies once."""
    return VerifyOut(verified=altcha.verify(body.payload))
