"""Property-based tests for the crypto and card-validation primitives."""

import dataclasses
import os

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.crypto import Crypto, CryptoError, StaticKeyProvider
from app.services.tokenizer_engine import luhn_valid

_blob = st.binary(min_size=0, max_size=2048)
_aad = st.binary(min_size=1, max_size=64)


def _crypto(*ids: str, active: str) -> Crypto:
    return Crypto(StaticKeyProvider({i: os.urandom(32) for i in ids}, active))


@settings(max_examples=100, deadline=None)
@given(_blob, _aad)
def test_roundtrip_for_arbitrary_plaintext(plaintext, aad):
    c = _crypto("v1", active="v1")
    assert c.decrypt(c.encrypt(plaintext, aad), aad) == plaintext


@settings(max_examples=100, deadline=None)
@given(st.binary(min_size=1, max_size=256), _aad, st.data())
def test_any_single_bit_flip_in_ciphertext_nonce_or_wrapped_dek_is_detected(plaintext, aad, data):
    c = _crypto("v1", active="v1")
    env = c.encrypt(plaintext, aad)
    field = data.draw(st.sampled_from(["ciphertext", "nonce", "wrapped_dek"]))
    raw = bytearray(getattr(env, field))
    pos = data.draw(st.integers(0, len(raw) - 1))
    raw[pos] ^= 1 << data.draw(st.integers(0, 7))
    with pytest.raises(CryptoError):
        c.decrypt(dataclasses.replace(env, **{field: bytes(raw)}), aad)


@settings(max_examples=50, deadline=None)
@given(_blob, _aad, _aad)
def test_wrong_aad_never_decrypts(plaintext, aad, other):
    if aad == other:
        return
    c = _crypto("v1", active="v1")
    with pytest.raises(CryptoError):
        c.decrypt(c.encrypt(plaintext, aad), other)


@settings(max_examples=50, deadline=None)
@given(_blob, _aad)
def test_rewrap_preserves_plaintext_and_moves_to_the_active_key(plaintext, aad):
    keys = {"v1": os.urandom(32), "v2": os.urandom(32)}
    old = Crypto(StaticKeyProvider(keys, "v1")).encrypt(plaintext, aad)
    new_crypto = Crypto(StaticKeyProvider(keys, "v2"))
    moved = new_crypto.rewrap(old)
    assert moved.key_id == "v2" and moved.ciphertext == old.ciphertext
    assert new_crypto.decrypt(moved, aad) == plaintext


def _luhn_check_digit(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


@given(st.text(alphabet="0123456789", min_size=12, max_size=18))
def test_luhn_accepts_exactly_the_numbers_with_the_right_check_digit(body):
    assert luhn_valid(body + _luhn_check_digit(body))


@given(st.text(alphabet="0123456789", min_size=12, max_size=18), st.integers(1, 9))
def test_luhn_rejects_a_wrong_check_digit(body, delta):
    good = int(_luhn_check_digit(body))
    assert not luhn_valid(body + str((good + delta) % 10))


@given(st.text(max_size=30))
def test_luhn_never_raises_on_arbitrary_text(text):
    assert isinstance(luhn_valid(text), bool)
