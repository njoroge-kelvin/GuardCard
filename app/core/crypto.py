"""Envelope encryption (AES-256-GCM) with versioned key-encryption keys.

Design
------
* Every protected value gets its own random 256-bit data key (DEK).
* The value is encrypted with the DEK (AES-256-GCM, random 96-bit nonce, caller
  supplied AAD binding the ciphertext to its record).
* The DEK is wrapped (also AES-256-GCM) by a master key-encryption key (KEK)
  identified by ``key_id``. KEKs come from configuration, so swapping in a KMS
  means implementing ``KeyProvider`` and nothing else changes.
* Rotation: add a new KEK, make it active, then ``rewrap`` every envelope. Only
  the small wrapped DEK is re-encrypted; payload ciphertext is untouched.

Plaintext PANs never reach this module's storage side effects: callers receive
an ``Envelope`` and persist its fields.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

KEY_BYTES = 32
NONCE_BYTES = 12


class CryptoError(Exception):
    """Raised for any configuration or decryption failure. Never includes plaintext."""


@dataclass(frozen=True)
class Envelope:
    key_id: str
    wrapped_dek: bytes  # nonce || AES-GCM(KEK, dek)
    nonce: bytes
    ciphertext: bytes


class KeyProvider(Protocol):
    active_key_id: str

    def wrap(self, key_id: str, dek: bytes) -> bytes: ...

    def unwrap(self, key_id: str, wrapped: bytes) -> bytes: ...


class StaticKeyProvider:
    """KEKs held in process memory, loaded from configuration."""

    def __init__(self, keys: dict[str, bytes], active_key_id: str) -> None:
        if not keys:
            raise CryptoError("No encryption keys configured")
        if active_key_id not in keys:
            raise CryptoError("ENCRYPTION_ACTIVE_KEY_ID is not present in ENCRYPTION_KEYS")
        for key_id, key in keys.items():
            if len(key) != KEY_BYTES:
                raise CryptoError(f"Encryption key '{key_id}' must be exactly {KEY_BYTES} bytes")
        self._keys = keys
        self.active_key_id = active_key_id

    def _aead(self, key_id: str) -> AESGCM:
        try:
            return AESGCM(self._keys[key_id])
        except KeyError:
            raise CryptoError(f"Unknown encryption key id '{key_id}'") from None

    def wrap(self, key_id: str, dek: bytes) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead(key_id).encrypt(nonce, dek, key_id.encode())

    def unwrap(self, key_id: str, wrapped: bytes) -> bytes:
        nonce, ct = wrapped[:NONCE_BYTES], wrapped[NONCE_BYTES:]
        try:
            return self._aead(key_id).decrypt(nonce, ct, key_id.encode())
        except InvalidTag:
            raise CryptoError("Data key unwrap failed (wrong or corrupted key)") from None


def parse_keys(raw: str) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    for item in filter(None, (p.strip() for p in raw.split(","))):
        key_id, sep, b64 = item.partition(":")
        if not sep or not key_id or not b64:
            raise CryptoError("ENCRYPTION_KEYS entries must look like 'key_id:base64key'")
        try:
            keys[key_id] = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise CryptoError(f"Encryption key '{key_id}' is not valid base64") from None
    return keys


class Crypto:
    def __init__(self, provider: KeyProvider) -> None:
        self._provider = provider

    @property
    def active_key_id(self) -> str:
        return self._provider.active_key_id

    def encrypt(self, plaintext: bytes, aad: bytes) -> Envelope:
        dek = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(dek).encrypt(nonce, plaintext, aad)
        key_id = self._provider.active_key_id
        return Envelope(key_id, self._provider.wrap(key_id, dek), nonce, ciphertext)

    def decrypt(self, env: Envelope, aad: bytes) -> bytes:
        dek = self._provider.unwrap(env.key_id, env.wrapped_dek)
        try:
            return AESGCM(dek).decrypt(env.nonce, env.ciphertext, aad)
        except InvalidTag:
            # Wrong AAD (record swapped) or tampered ciphertext.
            raise CryptoError("Decryption failed (tampered data or mismatched record)") from None

    def rewrap(self, env: Envelope) -> Envelope:
        """Re-wrap the data key under the active KEK. Payload ciphertext is unchanged."""
        if env.key_id == self._provider.active_key_id:
            return env
        dek = self._provider.unwrap(env.key_id, env.wrapped_dek)
        key_id = self._provider.active_key_id
        return Envelope(key_id, self._provider.wrap(key_id, dek), env.nonce, env.ciphertext)


def fingerprint(value: str, key: bytes) -> str:
    """Keyed, deterministic digest used for duplicate detection / lookup.

    HMAC (not a bare hash): a PAN has ~10^15 possibilities, so an unkeyed hash is
    brute-forceable. The key is separate from every encryption key.
    """
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def load_fingerprint_key(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise CryptoError("FINGERPRINT_KEY is not valid base64") from None
    if len(key) < 32:
        raise CryptoError("FINGERPRINT_KEY must decode to at least 32 bytes")
    return key


@lru_cache
def get_crypto() -> Crypto:
    keys = parse_keys(settings.ENCRYPTION_KEYS)
    return Crypto(StaticKeyProvider(keys, settings.ENCRYPTION_ACTIVE_KEY_ID))


@lru_cache
def get_fingerprint_key() -> bytes:
    return load_fingerprint_key(settings.FINGERPRINT_KEY)


def validate_security_config() -> None:
    """Fail fast at startup. Raises CryptoError/RuntimeError on bad configuration."""
    get_crypto()
    get_fingerprint_key()
    if len(settings.SECRET_KEY) < 32:
        raise RuntimeError("SECRET_KEY must be set to at least 32 characters")
    if settings.ENVIRONMENT == "production":
        if "*" in settings.cors_origins:
            raise RuntimeError("BACKEND_CORS_ORIGINS must not be '*' in production")
        if settings.EVIDENCE_STORAGE_BACKEND == "s3" and not settings.EVIDENCE_S3_BUCKET:
            raise RuntimeError("EVIDENCE_S3_BUCKET is required for the s3 evidence backend")
