"""Password hashing (passlib/bcrypt) and JWT issuance/verification (access + refresh, rotatable keys)."""

from functools import lru_cache

from passlib.context import CryptContext

from app.core.config import settings


# --- passwords ---------------------------------------------------------------------------
# `bcrypt_sha256` is passlib's bcrypt variant that pre-hashes the password, so long passphrases are
# neither truncated at 72 bytes nor rejected (plain bcrypt does one or the other, depending on version).
# verify() uses a constant-time comparison inside the bcrypt library.
@lru_cache
def _context(rounds: int) -> CryptContext:
    return CryptContext(schemes=["bcrypt_sha256"], bcrypt_sha256__rounds=rounds)


def hash_password(password: str) -> str:
    return _context(settings.BCRYPT_ROUNDS).hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _context(settings.BCRYPT_ROUNDS).verify(password, hashed)
    except (ValueError, TypeError):  # malformed / unrecognised hash
        return False


def needs_rehash(hashed: str) -> bool:
    """True when the stored hash uses a lower work factor than currently configured."""
    return _context(settings.BCRYPT_ROUNDS).needs_update(hashed)


@lru_cache
def dummy_hash() -> str:
    # Verified against when the account doesn't exist, to equalise timing (avoids user enumeration).
    return hash_password("guardcard-dummy-password")
