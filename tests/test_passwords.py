import pytest

from app.core import security
from app.core.config import settings


def test_hash_and_verify_roundtrip():
    h = security.hash_password("correct horse battery staple")
    assert h != "correct horse battery staple" and h.startswith("$bcrypt-sha256$")
    assert security.verify_password("correct horse battery staple", h)
    assert not security.verify_password("wrong", h)


def test_hashes_are_salted():
    assert security.hash_password("same") != security.hash_password("same")


@pytest.mark.parametrize("pw", ["a" * 72, "a" * 100, "a" * 128, "pässwörd-ünïcode-密码-🔐"])
def test_long_and_unicode_passwords_are_fully_significant(pw):
    h = security.hash_password(pw)
    assert security.verify_password(pw, h)
    assert not security.verify_password(
        pw + "x", h
    )  # nothing silently truncated at bcrypt's 72-byte limit


def test_work_factor_is_configurable(monkeypatch):
    monkeypatch.setattr(settings, "BCRYPT_ROUNDS", 5)
    h5 = security.hash_password("pw")
    assert ",r=5$" in h5 and not security.needs_rehash(h5)
    monkeypatch.setattr(settings, "BCRYPT_ROUNDS", 6)
    assert security.needs_rehash(
        h5
    )  # raising the work factor flags old hashes for upgrade at next login
    assert ",r=6$" in security.hash_password("pw")


def test_malformed_hash_is_rejected_not_raised():
    for bad in ("", "not-a-hash", "$2b$12$tooshort"):
        assert security.verify_password("pw", bad) is False


def test_dummy_hash_verifies_nothing_real():
    assert not security.verify_password("anything", security.dummy_hash())
