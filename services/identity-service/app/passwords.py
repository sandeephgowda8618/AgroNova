"""Password hashing (NFR-PLT-SEC-006) and password policy (BR-IDN-002)."""
import pathlib
import re
from functools import lru_cache

from agn_common.errors import AgnError
from argon2 import PasswordHasher, low_level
from argon2.exceptions import InvalidHashError, VerificationError

HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16, type=low_level.Type.ID)
MIN_LENGTH = 10
BLOCKLIST_FILE = pathlib.Path(__file__).resolve().parents[1] / "data" / "breached_passwords.txt"
_DUMMY_HASH = HASHER.hash("agronova-timing-equaliser-1")


def hash_password(password: str) -> str:
    return HASHER.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Constant-ish time: an unknown account still costs one Argon2 verification (no enumeration by timing)."""
    try:
        return HASHER.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return HASHER.check_needs_rehash(stored_hash)


@lru_cache(maxsize=1)
def blocklist() -> frozenset[str]:
    if not BLOCKLIST_FILE.exists():
        return frozenset()
    return frozenset(line.strip().lower() for line in BLOCKLIST_FILE.read_text().splitlines() if line.strip())


def policy_failures(password: str, mobile_e164: str | None, email: str | None) -> list[str]:
    failures = []
    if len(password) < MIN_LENGTH:
        failures.append("TOO_SHORT")
    if not (re.search(r"[^\W\d_]", password) and re.search(r"\d", password)):
        failures.append("NEEDS_LETTER_AND_DIGIT")
    if password.lower() in blocklist():
        failures.append("COMMONLY_BREACHED")
    lowered = password.lower()
    if (mobile_e164 and mobile_e164[-10:] in password) or (email and email.split("@")[0].lower() in lowered):
        failures.append("CONTAINS_IDENTIFIER")
    return failures


def enforce_policy(password: str, mobile_e164: str | None, email: str | None) -> None:
    failures = policy_failures(password, mobile_e164, email)
    if failures:
        messages = {
            "TOO_SHORT": f"Use at least {MIN_LENGTH} characters.",
            "NEEDS_LETTER_AND_DIGIT": "Use at least one letter and one number.",
            "COMMONLY_BREACHED": "This password is too common. Choose another.",
            "CONTAINS_IDENTIFIER": "Do not use your mobile number or email in the password.",
        }
        raise AgnError("IDN_WEAK_PASSWORD", " ".join(messages[f] for f in failures), http_status=422,
                       details=[{"field": "password", "reason": f} for f in failures], rule="BR-IDN-002")
