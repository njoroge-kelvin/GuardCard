from app.core.config import settings


async def test_api_responses_carry_security_headers(client):
    r = await client.get("/health")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "x-request-id" in r.headers


async def test_error_responses_carry_them_too(client):
    r = await client.get("/disputes")  # 401
    assert (
        r.status_code == 401
        and r.headers["x-content-type-options"] == "nosniff"
        and r.headers["cache-control"] == "no-store"
    )


async def test_hsts_is_off_by_default_outside_production_and_on_in_production(client, monkeypatch):
    assert "strict-transport-security" not in (await client.get("/health")).headers
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    h = (await client.get("/health")).headers["strict-transport-security"]
    assert "max-age=63072000" in h and "includeSubDomains" in h


async def test_hsts_can_be_forced_either_way(client, monkeypatch):
    monkeypatch.setattr(settings, "HSTS_ENABLED", True)
    assert "strict-transport-security" in (await client.get("/health")).headers
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "HSTS_ENABLED", False)
    assert "strict-transport-security" not in (await client.get("/health")).headers


def test_production_refuses_wildcard_cors(monkeypatch):
    import pytest

    from app.core.crypto import validate_security_config

    validate_security_config()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError, match="CORS"):
        validate_security_config()


def test_startup_validation_rejects_weak_or_missing_keys(monkeypatch):
    import pytest

    from app.core import crypto
    from app.core.security import AuthConfigError

    monkeypatch.setattr(settings, "JWT_KEYS", "k1:too-short")
    with pytest.raises(AuthConfigError):
        crypto.validate_security_config()
    monkeypatch.setattr(settings, "JWT_KEYS", "k1:" + "x" * 40)
    monkeypatch.setattr(settings, "JWT_ACTIVE_KEY_ID", "missing")
    with pytest.raises(AuthConfigError):
        crypto.validate_security_config()
