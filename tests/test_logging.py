import io
import json
import logging

import pytest

from app.core import logging as gclog
from tests.conftest import PASSWORD, VISA_PAN, tokenize

PANS = [
    "4111111111111111",
    "4111 1111 1111 1111",
    "4111-1111-1111-1111",
    "5555555555554444",
    "4111111111111112",
    "378282246310005",
    "4222222222222",
]


@pytest.fixture
def logbuf():
    """Route ALL logging (incl. uvicorn/httpx loggers) through the redacting JSON formatter into a buffer."""
    buf = io.StringIO()
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    gclog.configure_logging(stream=buf, level="DEBUG")
    yield buf
    root.handlers[:], root.level = saved


@pytest.mark.parametrize("pan", PANS)
def test_pan_shaped_values_are_redacted_everywhere_in_a_message(pan):
    out = gclog.redact(f"charge failed for card {pan} (retrying)")
    assert pan not in out and "[REDACTED]" in out and "retrying" in out


@pytest.mark.parametrize(
    "text",
    [
        "password=hunter2hunter2",
        "Authorization: Bearer abc.def.ghi",
        '{"cvv": "737"}',
        "pan: 4111111111111111",
        "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1MSJ9.c2lnbmF0dXJl",
        "api_key=sk_live_123",
    ],
)
def test_secrets_are_redacted_from_free_text(text):
    out = gclog.redact(text)
    for secret in ("hunter2", "abc.def.ghi", "737", "4111", "eyJ", "sk_live"):
        assert secret not in out


def test_innocent_text_is_left_alone():
    s = "dispute 6a9d27a7 moved to under_review in 12.5 ms (status 200) on 2026-12-19"
    assert gclog.redact(s) == s


def test_extra_fields_and_sensitive_keys_are_redacted_and_output_is_valid_json():
    buf = io.StringIO()
    gclog.configure_logging(stream=buf)
    logging.getLogger("t").info(
        "event %s",
        "4111111111111111",
        extra={
            "password": "x",
            "card": "4111 1111 1111 1111",
            "n": 4111111111111111,
            "ok": 5,
            "f": 1.5,
        },
    )
    entry = json.loads(buf.getvalue())
    assert (
        entry["password"] == "[REDACTED]"
        and "4111" not in buf.getvalue()
        and entry["ok"] == 5
        and entry["f"] == 1.5
    )
    assert entry["level"] == "INFO" and entry["logger"] == "t" and entry["ts"]


def test_exception_tracebacks_are_redacted():
    buf = io.StringIO()
    gclog.configure_logging(stream=buf)
    try:
        raise ValueError("bad card 4111111111111111")
    except ValueError:
        logging.getLogger("t").exception("boom")
    assert "4111111111111111" not in buf.getvalue() and "boom" in buf.getvalue()


async def test_pan_never_reaches_the_logs_through_any_request_path(client, merchant_h, logbuf):
    """Synthetic PANs sent in bodies, query strings, headers and error paths must not appear in log output."""
    pans = ["4111111111111111", "4000056655665556", "5105105105105100"]
    for pan in pans:
        await client.post(
            "/tokenize",
            json={"pan": pan, "exp_month": 12, "exp_year": 2099},
            headers=merchant_h,
        )  # success
        await client.post(
            "/tokenize",
            json={"pan": pan[:-1] + "0", "exp_month": 12, "exp_year": 2099},
            headers=merchant_h,
        )  # bad Luhn
        await client.post(
            "/tokenize",
            json={"pan": pan, "exp_month": 12, "exp_year": 2099, "cvv": "123"},
            headers=merchant_h,
        )  # 422
        await client.post(
            "/tokenize",
            content=f'{{"pan": "{pan}", broken'.encode(),
            headers={**merchant_h, "content-type": "application/json"},
        )
        await client.get(
            f"/disputes?note={pan}&cc={pan}", headers=merchant_h
        )  # PAN in a query string
        await client.get(f"/tokens/{pan}", headers=merchant_h)  # PAN in a path
        await client.get("/health", headers={"X-Debug": pan})
    logs = logbuf.getvalue()
    assert logs.strip(), "expected request log lines"
    for pan in pans:
        assert pan not in logs and pan[:-1] + "0" not in logs
    for line in logs.splitlines():
        json.loads(line)  # every line is valid structured JSON


async def test_access_log_is_structured_and_has_request_ids_but_no_bodies_or_queries(
    client, merchant_h, logbuf
):
    r = await client.get("/disputes?state=open", headers={**merchant_h, "X-Request-ID": "req-123"})
    entries = [json.loads(line) for line in logbuf.getvalue().splitlines()]
    access = [e for e in entries if e["logger"] == "guardcard.access"]
    assert (
        access
        and access[-1]["path"] == "/api/v1/disputes"
        and access[-1]["status"] == 200
        and access[-1]["request_id"] == "req-123"
    )
    assert r.headers["x-request-id"] == "req-123"
    assert (
        "state=open"
        not in logbuf.getvalue()
        .replace("HTTP Request", "")
        .split("guardcard.access")[1]
        .split("\n")[0]
    )


async def test_jwts_and_passwords_never_appear_in_logs(client, logbuf):
    from tests.conftest import make_user

    await make_user("log@example.com")
    pair = (
        await client.post("/auth/login", data={"username": "log@example.com", "password": PASSWORD})
    ).json()
    await client.get("/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    await client.post(
        "/auth/login",
        data={"username": "log@example.com", "password": "definitely-wrong-password"},
    )
    logs = logbuf.getvalue()
    assert pair["access_token"] not in logs and pair["refresh_token"] not in logs
    assert PASSWORD not in logs and "definitely-wrong-password" not in logs


async def test_unhandled_errors_are_logged_without_leaking_to_the_client(
    client, merchant_h, logbuf, monkeypatch
):
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.main import app

    async def boom(self):
        raise RuntimeError("db exploded for card 4111111111111111")

    monkeypatch.setattr(AsyncSession, "commit", boom)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test/api/v1",
    ) as c:
        r = await c.post(
            "/tokenize",
            json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099},
            headers=merchant_h,
        )
    assert r.status_code == 500 and "4111" not in r.text and "exploded" not in r.text
    assert "db exploded" in logbuf.getvalue() and "4111111111111111" not in logbuf.getvalue()
    _ = tokenize
