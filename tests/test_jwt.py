import time

from jose import jwt

from app.core import security
from app.core.config import settings
from tests.conftest import PASSWORD, make_user


def test_access_and_refresh_tokens_have_distinct_types():
    a, r = (
        security.create_access_token("u1", "admin"),
        security.create_refresh_token("u1", "admin"),
    )
    assert security.decode_token(a, "access")["sub"] == "u1"
    assert security.decode_token(r, "refresh")["role"] == "admin"
    assert security.decode_token(a, "refresh") is None  # an access token cannot be used to refresh
    assert security.decode_token(r, "access") is None  # a refresh token cannot call the API


def test_access_token_lifetime_defaults_to_15_minutes():
    claims = security.decode_token(security.create_access_token("u1", "admin"))
    assert claims["exp"] - claims["iat"] == 15 * 60


def test_expired_token_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)
    assert security.decode_token(security.create_access_token("u1", "admin")) is None


def test_tampered_signature_and_payload_are_rejected():
    tok = security.create_access_token("u1", "merchant_user")
    head, payload, sig = tok.split(".")
    assert security.decode_token(f"{head}.{payload}.{sig[:-2]}AA") is None
    forged = jwt.encode(
        {"sub": "u1", "role": "admin", "typ": "access", "exp": time.time() + 600},
        "wrong-secret-wrong-secret-wrong-secret",
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    assert security.decode_token(forged) is None


def test_alg_none_and_unknown_kid_are_rejected():
    import base64
    import json

    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    unsigned = f"{b64({'alg': 'none', 'kid': 'k1'})}.{b64({'sub': 'u1', 'typ': 'access', 'exp': time.time() + 600})}."
    assert security.decode_token(unsigned) is None
    other = jwt.encode(
        {"sub": "u1", "typ": "access", "exp": time.time() + 600},
        "x" * 40,
        algorithm="HS256",
        headers={"kid": "nope"},
    )
    assert security.decode_token(other) is None
    assert security.decode_token("garbage") is None


def test_signing_key_rotation(monkeypatch):
    old = security.create_access_token("u1", "admin")  # signed with k1
    monkeypatch.setattr(settings, "JWT_ACTIVE_KEY_ID", "k2")
    new = security.create_access_token("u1", "admin")
    assert (
        jwt.get_unverified_header(new)["kid"] == "k2"
        and jwt.get_unverified_header(old)["kid"] == "k1"
    )
    assert security.decode_token(old) and security.decode_token(
        new
    )  # both verify while k1 is still listed
    monkeypatch.setattr(settings, "JWT_KEYS", settings.JWT_KEYS.split(",")[1])  # k1 retired
    assert security.decode_token(old) is None and security.decode_token(new)


def test_jwt_key_config_validation():
    import pytest

    for bad in ("k1:short", "nocolon", ":secretsecretsecretsecretsecretsecret"):
        with pytest.raises(security.AuthConfigError):
            security.parse_jwt_keys(bad)


async def test_login_refresh_flow(client):
    await make_user("a@example.com")
    r = await client.post("/auth/login", data={"username": "a@example.com", "password": PASSWORD})
    assert r.status_code == 200
    pair = r.json()
    assert pair["expires_in"] == 900 and pair["token_type"] == "bearer"

    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    ).status_code == 200
    # refresh token is not an access token
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {pair['refresh_token']}"})
    ).status_code == 401

    r = await client.post("/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert r.status_code == 200 and r.json()["access_token"]
    # an access token cannot be exchanged
    assert (
        await client.post("/auth/refresh", json={"refresh_token": pair["access_token"]})
    ).status_code == 401
    assert (await client.post("/auth/refresh", json={"refresh_token": "junk"})).status_code == 401


async def test_refresh_stops_working_for_deactivated_users(client, admin_h):
    from sqlalchemy import text

    from app.db.session import AsyncSessionLocal

    _user, _ = await make_user("b@example.com")
    pair = (
        await client.post("/auth/login", data={"username": "b@example.com", "password": PASSWORD})
    ).json()
    async with AsyncSessionLocal() as db:
        await db.execute(text("update users set is_active = false where email = 'b@example.com'"))
        await db.commit()
    assert (
        await client.post("/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    ).status_code == 401
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    ).status_code == 401
