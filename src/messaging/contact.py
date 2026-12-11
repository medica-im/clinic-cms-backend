"""How a sender can be answered: an email, a phone, or both, checked without writing to either."""
from dataclasses import dataclass

import phonenumbers
from email_validator import EmailNotValidError, validate_email

from messaging import bridges

PHONE_REGION = "FR"


@dataclass(frozen=True)
class Contact:
    email: str | None
    # E.164, "+33612345678".
    phone: str | None


@dataclass(frozen=True)
class Problem:
    field: str  # "contact", "email" or "phone"
    code: str  # "missing", "invalid", "no_mail_domain" or "did_you_mean"
    suggestion: str | None = None


def _email(raw: str, confirmed: bool) -> str | Problem:
    try:
        address = validate_email(raw, check_deliverability=False).normalized
    except EmailNotValidError:
        return Problem("email", "invalid")
    local, domain = address.rsplit("@", 1)
    if bridges.receives_mail(domain) is False:
        return Problem("email", "no_mail_domain")
    better = bridges.suggest_domain(domain)
    if better and not confirmed:
        return Problem("email", "did_you_mean", f"{local}@{better}")
    return address


def _phone(raw: str) -> str | Problem:
    try:
        number = phonenumbers.parse(raw, PHONE_REGION)
    except phonenumbers.NumberParseException:
        return Problem("phone", "invalid")
    if not phonenumbers.is_valid_number(number):
        return Problem("phone", "invalid")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def check_contact(
    email: str | None, phone: str | None, *, email_confirmed: bool = False, required: bool = True
) -> Contact | list[Problem]:
    """The sender's contact as stored, or every problem with it.

    Not `required` for someone who can be answered in the app: what they give is still checked."""
    email, phone = (email or "").strip(), (phone or "").strip()
    if not email and not phone:
        return [Problem("contact", "missing")] if required else Contact(email=None, phone=None)
    checked_email = _email(email, email_confirmed) if email else None
    checked_phone = _phone(phone) if phone else None
    problems = [c for c in (checked_email, checked_phone) if isinstance(c, Problem)]
    return problems or Contact(email=checked_email, phone=checked_phone)
