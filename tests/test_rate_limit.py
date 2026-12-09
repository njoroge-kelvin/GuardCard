import pytest

from app.core.config import settings
from app.core.rate_limit import limiter
from tests.conftest import PASSWORD, VISA_PAN, make_user


@pytest.fixture
def limits_on(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    yield
    limiter.reset()


async def test_login_is_rate_limited_with_standard_headers(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN", "3/minute")
    await make_user("rl@example.com")
    codes, last = [], None
    for _ in range(5):
        last = await client.post(
            "/auth/login",
            data={"username": "rl@example.com", "password": "wrong-password!!"},
        )
        codes.append(last.status_code)
    assert codes == [401, 401, 401, 429, 429]
    assert (
        last.json()["detail"].startswith("Rate limit exceeded")
        and int(last.headers["retry-after"]) > 0
    )
    assert last.headers["x-ratelimit-limit"] == "3" and last.headers["x-ratelimit-remaining"] == "0"


async def test_successful_responses_carry_rate_limit_headers(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN", "10/minute")
    await make_user("rl2@example.com")
    r = await client.post("/auth/login", data={"username": "rl2@example.com", "password": PASSWORD})
    assert (
        r.status_code == 200
        and r.headers["x-ratelimit-limit"] == "10"
        and r.headers["x-ratelimit-remaining"] == "9"
    )


async def test_tokenize_has_its_own_limit(client, merchant_h, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_TOKENIZE", "2/minute")
    body = {"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099}
    codes = [
        (await client.post("/tokenize", json=body, headers=merchant_h)).status_code
        for _ in range(4)
    ]
    assert codes == [201, 200, 429, 429]


async def test_default_limit_applies_to_other_endpoints(client, merchant_h, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_DEFAULT", "3/minute")
    codes = [(await client.get("/auth/me", headers=merchant_h)).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


async def test_limits_are_off_when_disabled(client):
    await make_user("rl3@example.com")
    for _ in range(10):
        assert (
            await client.post(
                "/auth/login",
                data={"username": "rl3@example.com", "password": "wrong-password!!"},
            )
        ).status_code == 401


async def test_buckets_are_per_client_address(client, limits_on, monkeypatch):
    import httpx

    from app.main import app

    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN", "1/minute")
    form = {"username": "nobody@example.com", "password": "wrong-password!!"}
    codes = []
    for ip in ("10.0.0.1", "10.0.0.1", "10.0.0.2"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(ip, 1234)),
            base_url="http://test/api/v1",
        ) as c:
            codes.append((await c.post("/auth/login", data=form)).status_code)
    assert codes == [401, 429, 401]
