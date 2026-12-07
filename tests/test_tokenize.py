import base64
import json

import pytest
from sqlalchemy import select, text

from app.db.session import AsyncSessionLocal
from app.models.models import AuditLog, CardToken
from app.services import tokenizer_engine as tk
from tests.conftest import MC_PAN, VISA_PAN, tokenize


# --- pure helpers ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pan",
    ["4111111111111111", "5555555555554444", "4012888888881881", "2223003122003222"],
)
def test_luhn_accepts_valid(pan):
    assert tk.luhn_valid(pan)


@pytest.mark.parametrize("pan", ["4111111111111112", "5555555555554445", "1234567812345678"])
def test_luhn_rejects_invalid(pan):
    assert not tk.luhn_valid(pan)


def test_brand_detection():
    from app.models.enums import Network

    assert tk.detect_brand("4111111111111111") == Network.VISA
    assert tk.detect_brand("4222222222222") == Network.VISA
    assert tk.detect_brand("5555555555554444") == Network.MASTERCARD
    assert tk.detect_brand("2223003122003222") == Network.MASTERCARD
    assert tk.detect_brand("378282246310005") is None  # Amex unsupported
    assert tk.detect_brand("6011111111111117") is None


def test_normalize_pan_is_ascii_digits_only():
    assert tk.normalize_pan("4111 1111-1111 1111") == "4111111111111111"
    for bad in ("4111abcd", "4111111111111\u00b9\u00b9\u00b9", "\u0665" * 16, ""):
        with pytest.raises(tk.TokenizationError):
            tk.normalize_pan(bad)


def test_card_data_repr_hides_pan():
    assert "4111" not in repr(tk.CardData(pan="4111111111111111", exp_month=1, exp_year=2099))


# --- endpoint ------------------------------------------------------------------------------------
async def test_tokenize_returns_token_without_pan(client, merchant_h):
    r = await client.post(
        "/tokenize",
        json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099},
        headers=merchant_h,
    )
    assert r.status_code == 201
    body = r.json()
    assert (
        body["token"].startswith("tok_")
        and body["brand"] == "visa"
        and body["last4"] == "1111"
        and body["bin"] == "411111"
    )
    assert "4111111111111111" not in r.text and "pan" not in body and "fingerprint" not in body


async def test_tokenize_is_idempotent_per_merchant_and_refreshes_expiry(
    client, merchant_h, other_h
):
    t1 = await tokenize(client, merchant_h, year=2090)
    r = await client.post(
        "/tokenize",
        json={"pan": "4111-1111-1111-1111", "exp_month": 1, "exp_year": 2095},
        headers=merchant_h,
    )
    assert r.status_code == 200 and r.json()["token"] == t1
    async with AsyncSessionLocal() as db:
        card = (await db.execute(select(CardToken).where(CardToken.token == t1))).scalar_one()
        assert tk._decrypt(card).exp_year == 2095  # reissued card keeps its token, expiry updated
    assert await tokenize(client, other_h) != t1  # tokens are not shared across merchants


async def test_no_plaintext_pan_anywhere_at_rest(client, merchant_h):
    await tokenize(client, merchant_h)
    await tokenize(client, merchant_h, MC_PAN)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("select * from card_tokens"))).mappings().all()
    assert len(rows) == 2
    for pan in ("4111111111111111", MC_PAN):
        needle = pan.encode()
        for row in rows:
            for v in row.values():
                blob = v if isinstance(v, bytes) else str(v).encode()
                assert needle not in blob and base64.b64encode(needle) not in blob
    assert {r["last4"] for r in rows} == {"1111", "4444"} and {r["bin"] for r in rows} == {
        "411111",
        "555555",
    }


async def test_table_has_no_pan_like_column_and_is_documented():
    from app.models.models import CardToken as C

    assert "pan" not in {c.name for c in C.__table__.columns} and "cvv" not in {
        c.name for c in C.__table__.columns
    }
    assert "NO column holding a raw PAN" in C.__table__.comment


@pytest.mark.parametrize(
    "payload",
    [
        {"pan": "4111111111111112", "exp_month": 12, "exp_year": 2099},
        {"pan": "378282246310005", "exp_month": 12, "exp_year": 2099},
        {"pan": VISA_PAN, "exp_month": 13, "exp_year": 2099},
        {"pan": VISA_PAN, "exp_month": 1, "exp_year": 2020},
        {"pan": "not-a-card-number", "exp_month": 1, "exp_year": 2099},
        {"pan": "4111111111111\u00b9\u00b9\u00b9", "exp_month": 1, "exp_year": 2099},
    ],
)
async def test_tokenize_rejects_invalid_cards(client, merchant_h, payload):
    assert (await client.post("/tokenize", json=payload, headers=merchant_h)).status_code == 422


async def test_cvv_is_refused_and_validation_errors_never_echo_input(client, merchant_h):
    r = await client.post(
        "/tokenize",
        headers=merchant_h,
        json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099, "cvv": "123"},
    )
    assert r.status_code == 422 and "123" not in r.text and "4111" not in r.text
    assert "cvv" in json.dumps(r.json()["detail"][0]["loc"])
    r = await client.post(
        "/tokenize",
        headers=merchant_h,
        json={"pan": "4111111111111111", "exp_month": "x", "exp_year": 2099},
    )
    assert r.status_code == 422 and "4111111111111111" not in r.text and "input" not in r.text


async def test_tokens_are_isolated_between_merchants(client, merchant_h, other_h):
    token = await tokenize(client, merchant_h)
    assert (await client.get(f"/tokens/{token}", headers=merchant_h)).status_code == 200
    assert (await client.get(f"/tokens/{token}", headers=other_h)).status_code == 404
    assert (await client.get("/tokens", headers=other_h)).json() == []
    assert len((await client.get("/tokens", headers=merchant_h)).json()) == 1


async def test_detokenize_is_service_only_audited_and_returns_the_pan(client, merchant):
    user, h = merchant
    token = await tokenize(client, h)
    for path in (
        f"/tokens/{token}/detokenize",
        f"/tokens/{token}/pan",
        "/detokenize",
    ):  # no HTTP route exists
        assert (await client.get(path, headers=h)).status_code in (404, 405)
    async with AsyncSessionLocal() as db:
        card = (await db.execute(select(CardToken).where(CardToken.token == token))).scalar_one()
        data = tk.detokenize(db, card, user, purpose="unit test")
        await db.commit()
        assert data.pan == "4111111111111111" and (data.exp_month, data.exp_year) == (
            12,
            2099,
        )
        rows = (
            (await db.execute(select(AuditLog).where(AuditLog.action == "card.detokenize")))
            .scalars()
            .all()
        )
    assert (
        len(rows) == 1
        and rows[0].actor_id == user.id
        and rows[0].detail == {"purpose": "unit test"}
    )
    assert "4111" not in json.dumps(rows[0].detail)


async def test_tokenize_is_audited_without_card_data(client, merchant_h):
    await tokenize(client, merchant_h)
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(select(AuditLog).where(AuditLog.action == "card.tokenize"))
        ).scalar_one()
    assert row.detail == {"brand": "visa", "last4": "1111"}


async def test_unicode_pans_cannot_create_duplicate_cards(client, merchant_h):
    arabic = "".join(chr(0x0660 + int(c)) for c in "5555555555554444")
    assert (
        await client.post(
            "/tokenize",
            json={"pan": arabic, "exp_month": 1, "exp_year": 2099},
            headers=merchant_h,
        )
    ).status_code == 422
