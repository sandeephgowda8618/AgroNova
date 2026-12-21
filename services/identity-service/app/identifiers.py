"""Login identifiers (BR-IDN-001): mobile numbers normalised to E.164, email addresses lower-cased."""
import re

from agn_common.errors import AgnError

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalise_mobile(raw: str | None, default_country: str = "91") -> str | None:
    if raw is None or not raw.strip():
        return None
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if not digits.startswith("+"):
        digits = digits.lstrip("0")
        digits = f"+{default_country}{digits}" if len(digits) == 10 else f"+{digits}"
    if not re.fullmatch(r"\+[1-9]\d{7,14}", digits):
        raise AgnError("PLT_VALIDATION_FAILED", "Enter a valid mobile number.",
                       details=[{"field": "mobile", "reason": "INVALID_MOBILE"}])
    return digits


def normalise_email(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    email = raw.strip().lower()
    if not _EMAIL.match(email) or len(email) > 254:
        raise AgnError("PLT_VALIDATION_FAILED", "Enter a valid email address.",
                       details=[{"field": "email", "reason": "INVALID_EMAIL"}])
    return email


def split_identifier(identifier: str) -> tuple[str | None, str | None]:
    """A single login field may hold either an email or a mobile number. Returns (mobile_e164, email)."""
    if "@" in identifier:
        return None, normalise_email(identifier)
    return normalise_mobile(identifier), None
