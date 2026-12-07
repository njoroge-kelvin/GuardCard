"""Password hashing (passlib/bcrypt) and JWT issuance/verification (access + refresh, rotatable keys)."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

ALGORITHM = "HS256"
TokenType = Literal["access", "refresh"]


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


# --- JWT ---------------------------------------------------------------------------------
class AuthConfigError(Exception):
    pass


def parse_jwt_keys(raw: str) -> dict[str, str]:
    keys: dict[str, str] = {}
    for item in filter(None, (p.strip() for p in raw.split(","))):
        kid, sep, secret = item.partition(":")
        if not sep or not kid or len(secret) < 32:
            raise AuthConfigError(
                "JWT_KEYS entries must look like 'key_id:secret' with a secret of >= 32 characters"
            )
        keys[kid] = secret
    return keys


def _keys() -> dict[str, str]:
    keys = parse_jwt_keys(settings.JWT_KEYS)
    if not keys or settings.JWT_ACTIVE_KEY_ID not in keys:
        raise AuthConfigError("JWT_KEYS must be set and contain JWT_ACTIVE_KEY_ID")
    return keys


def validate_jwt_config() -> None:
    _keys()


def create_token(subject: str, role: str, token_type: TokenType = "access") -> str:
    lifetime = (
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        if token_type == "access"
        else timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    )
    now = datetime.now(UTC)
    claims = {
        "sub": subject,
        "role": role,
        "typ": token_type,
        "iat": now,
        "exp": now + lifetime,
    }
    kid = settings.JWT_ACTIVE_KEY_ID
    return jwt.encode(claims, _keys()[kid], algorithm=ALGORITHM, headers={"kid": kid})


def create_access_token(subject: str, role: str) -> str:
    return create_token(subject, role, "access")


def create_refresh_token(subject: str, role: str) -> str:
    return create_token(subject, role, "refresh")


def decode_token(token: str, expected_type: TokenType = "access") -> dict[str, Any] | None:
    """Verify signature (key chosen by the header's `kid`), expiry and token type. None if invalid."""
    try:
        header = jwt.get_unverified_header(token)
        secret = _keys().get(header.get("kid", ""))
        if secret is None or header.get("alg") != ALGORITHM:
            return None
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if claims.get("typ") != expected_type or "sub" not in claims:
        return None
    return claims
