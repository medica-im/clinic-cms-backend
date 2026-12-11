"""How a sender can be answered: an email, a phone, or both, never neither.

Nothing is ever written to the sender (an automatic mail would let anyone send
our mail to any address), so the address is checked as it is typed: its
syntax, whether its domain receives mail, and a likely typo in a common
domain, which the sender confirms or corrects. A DNS failure proves nothing
and lets the address through. A phone is kept in its international form.
"""

import pytest

from messaging import bridges
from messaging.contact import Contact, Problem, check_contact

pytestmark = pytest.mark.no_db


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    """Every domain receives mail and none looks mistyped, unless a test says otherwise."""
    answers = {"receives": True, "suggestion": None}
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: answers["receives"])
    monkeypatch.setattr(bridges, "suggest_domain", lambda domain: answers["suggestion"])
    return answers


@pytest.mark.parametrize("email, phone", [(None, None), ("", "  "), ("   ", None)])
def test_a_message_with_no_way_to_answer_is_refused(email, phone):
    assert check_contact(email, phone) == [Problem("contact", "missing")]


def test_a_french_phone_alone_is_enough_and_kept_international():
    assert check_contact(None, "06 12 34 56 78") == Contact(email=None, phone="+33612345678")


def test_a_foreign_phone_is_accepted():
    assert check_contact(None, "+44 20 7946 0958") == Contact(email=None, phone="+442079460958")


@pytest.mark.parametrize("phone", ["12", "06 12", "not a number", "+33 1"])
def test_a_phone_that_cannot_exist_is_refused(phone):
    assert check_contact(None, phone) == [Problem("phone", "invalid")]


def test_an_email_alone_is_enough():
    assert check_contact("jean@example.org", None) == Contact(email="jean@example.org", phone=None)


def test_the_email_domain_is_written_in_lower_case():
    assert check_contact("  Jean@Example.ORG ", None) == Contact(email="Jean@example.org", phone=None)


@pytest.mark.parametrize("email", ["jean", "jean@", "@example.org", "jean@@example.org", "jean@example"])
def test_an_email_that_is_not_an_address_is_refused(email):
    assert check_contact(email, None) == [Problem("email", "invalid")]


def test_an_email_whose_domain_receives_no_mail_is_refused(dns):
    dns["receives"] = False

    assert check_contact("jean@example.org", None) == [Problem("email", "no_mail_domain")]


def test_a_dns_failure_lets_the_email_through(dns):
    dns["receives"] = None

    assert check_contact("jean@example.org", None) == Contact(email="jean@example.org", phone=None)


def test_a_likely_typo_is_offered_until_the_sender_confirms(dns):
    dns["suggestion"] = "gmail.com"

    assert check_contact("jean@gmial.com", None) == [Problem("email", "did_you_mean", "jean@gmail.com")]
    assert check_contact("jean@gmial.com", None, email_confirmed=True) == Contact(
        email="jean@gmial.com", phone=None
    )


def test_every_problem_is_reported_at_once():
    assert check_contact("jean", "12") == [Problem("email", "invalid"), Problem("phone", "invalid")]


@pytest.mark.no_db
def test_contact_may_be_left_out_when_the_sender_can_be_answered_in_the_app(monkeypatch):
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: True)

    assert check_contact(None, None, required=False) == Contact(email=None, phone=None)


@pytest.mark.no_db
def test_a_contact_given_anyway_is_still_checked(monkeypatch):
    monkeypatch.setattr(bridges, "receives_mail", lambda domain: True)

    assert check_contact(None, "123", required=False) == [Problem("phone", "invalid")]
