import base64
import os

import pytest

from app.core.crypto import (
    Crypto,
    CryptoError,
    StaticKeyProvider,
    fingerprint,
    load_fingerprint_key,
    parse_keys,
)


def _crypto(active="v1", **keys) -> Crypto:
    keys = keys or {"v1": os.urandom(32)}
    return Crypto(StaticKeyProvider(keys, active))


def test_roundtrip_and_ciphertext_hides_plaintext():
    c = _crypto()
    env = c.encrypt(b"4111111111111111", b"card:1")
    assert b"4111111111111111" not in env.ciphertext + env.wrapped_dek
    assert c.decrypt(env, b"card:1") == b"4111111111111111"


def test_each_encryption_uses_fresh_nonce_and_data_key():
    c = _crypto()
    a, b = c.encrypt(b"same", b"x"), c.encrypt(b"same", b"x")
    assert a.nonce != b.nonce and a.wrapped_dek != b.wrapped_dek and a.ciphertext != b.ciphertext


def test_wrong_aad_is_rejected():
    c = _crypto()
    env = c.encrypt(b"secret", b"card:1")
    with pytest.raises(CryptoError):
        c.decrypt(env, b"card:2")  # ciphertext moved to another record


def test_tampered_ciphertext_is_rejected():
    c = _crypto()
    env = c.encrypt(b"secret", b"a")
    bad = type(env)(
        env.key_id,
        env.wrapped_dek,
        env.nonce,
        env.ciphertext[:-1] + bytes([env.ciphertext[-1] ^ 1]),
    )
    with pytest.raises(CryptoError):
        c.decrypt(bad, b"a")


def test_wrong_master_key_is_rejected():
    env = _crypto(v1=b"\x01" * 32).encrypt(b"secret", b"a")
    with pytest.raises(CryptoError):
        _crypto(v1=b"\x09" * 32).decrypt(env, b"a")


def test_rotation_rewraps_without_touching_payload():
    k1, k2 = os.urandom(32), os.urandom(32)
    old = Crypto(StaticKeyProvider({"v1": k1}, "v1"))
    env = old.encrypt(b"secret", b"a")

    new = Crypto(StaticKeyProvider({"v1": k1, "v2": k2}, "v2"))
    rewrapped = new.rewrap(env)
    assert rewrapped.key_id == "v2" and rewrapped.ciphertext == env.ciphertext
    assert new.decrypt(rewrapped, b"a") == b"secret"

    retired_v1 = Crypto(StaticKeyProvider({"v2": k2}, "v2"))  # v1 removed after rotation
    assert retired_v1.decrypt(rewrapped, b"a") == b"secret"
    with pytest.raises(CryptoError):
        retired_v1.decrypt(env, b"a")


def test_rewrap_is_noop_for_active_key():
    c = _crypto()
    env = c.encrypt(b"x", b"a")
    assert c.rewrap(env) is env


def test_provider_validation():
    with pytest.raises(CryptoError):
        StaticKeyProvider({}, "v1")
    with pytest.raises(CryptoError):
        StaticKeyProvider({"v1": b"\x00" * 32}, "v2")
    with pytest.raises(CryptoError):
        StaticKeyProvider({"v1": b"short"}, "v1")  # not AES-256


def test_parse_keys():
    b64 = base64.b64encode(b"\x07" * 32).decode()
    assert parse_keys(f"a:{b64}, b:{b64}") == {"a": b"\x07" * 32, "b": b"\x07" * 32}
    for bad in ("nocolon", "a:", ":abc", "a:!!notbase64!!"):
        with pytest.raises(CryptoError):
            parse_keys(bad)


def test_fingerprint_is_keyed_and_deterministic():
    k1, k2 = b"\x01" * 32, b"\x02" * 32
    assert fingerprint("4111111111111111", k1) == fingerprint("4111111111111111", k1)
    assert fingerprint("4111111111111111", k1) != fingerprint("4111111111111111", k2)
    assert "4111" not in fingerprint("4111111111111111", k1)


def test_fingerprint_key_must_be_strong():
    with pytest.raises(CryptoError):
        load_fingerprint_key(base64.b64encode(b"short").decode())
    with pytest.raises(CryptoError):
        load_fingerprint_key("%%%")
