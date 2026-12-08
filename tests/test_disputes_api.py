import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import AsyncSessionLocal
from app.models.models import Dispute
from tests.conftest import (
    MC_PAN,
    VISA_PAN,
    dispute_body,
    open_dispute,
    tokenize,
)


# --- model constraints (#16) ----------------------------------------------------------------------
async def test_state_column_has_a_check_constraint(client, merchant_h):
    await open_dispute(client, merchant_h)
    async with AsyncSessionLocal() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text("update disputes set state = 'bogus'"))
            await db.commit()


async def test_dispute_links_to_reason_code_and_card_token_by_foreign_key(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(Dispute))).scalar_one()
        assert (
            row.reason_code_id is not None
            and row.card_token_id is not None
            and row.reason_code.code == d["reason_code"]
        )
        assert row.amount_minor == 12500 and row.currency == "USD"


# --- create (#18) --------------------------------------------------------------------------------------
async def test_create_classifies_and_maps_reason_code_by_network(client, merchant_h):
    claim = {"cardholder_reason": "did_not_authorize", "card_present": False}
    v = await open_dispute(client, merchant_h, VISA_PAN, claim=claim, transaction_id="t1")
    m = await open_dispute(client, merchant_h, MC_PAN, claim=claim, transaction_id="t2")
    assert (v["network"], v["category"], v["reason_code"]) == (
        "visa",
        "fraud_no_auth_card_absent",
        "10.4",
    )
    assert (m["network"], m["reason_code"], m["reason_description"]) == (
        "mastercard",
        "4837",
        "No Cardholder Authorization",
    )
    assert (
        v["state"] == "open"
        and v["currency"] == "USD"
        and v["card_last4"] == "1111"
        and not v["needs_manual_review"]
    )
    assert [(h["from_state"], h["to_state"]) for h in v["state_history"]] == [(None, "open")]


async def test_duplicate_dispute_for_transaction_conflicts(client, merchant_h):
    token = await tokenize(client, merchant_h)
    assert (
        await client.post("/disputes", json=dispute_body(token), headers=merchant_h)
    ).status_code == 201
    assert (
        await client.post("/disputes", json=dispute_body(token), headers=merchant_h)
    ).status_code == 409


@pytest.mark.parametrize(
    "over",
    [
        {"amount_minor": 0},
        {"amount_minor": -5},
        {"currency": "usdx"},
        {"claim": {"cardholder_reason": "nope"}},
        {"claim": {}},
        {"transaction_date": "2999-01-01"},
        {"unexpected": 1},
        {"claim_type": "goods_not_received"},
    ],
)
async def test_create_validation(client, merchant_h, over):
    token = await tokenize(client, merchant_h)
    assert (
        await client.post("/disputes", json=dispute_body(token, **over), headers=merchant_h)
    ).status_code == 422


async def test_unknown_or_foreign_card_token_is_404(client, merchant_h, other_h):
    token = await tokenize(client, merchant_h)
    assert (
        await client.post("/disputes", json=dispute_body(token), headers=other_h)
    ).status_code == 404
    assert (
        await client.post("/disputes", json=dispute_body("tok_nope"), headers=merchant_h)
    ).status_code == 404


async def test_list_filters_and_paginates(client, merchant_h, other_h, admin_h):
    await open_dispute(
        client,
        merchant_h,
        transaction_id="t0",
        claim={"cardholder_reason": "did_not_receive"},
    )
    await open_dispute(
        client,
        merchant_h,
        MC_PAN,
        transaction_id="t1",
        claim={"cardholder_reason": "charged_twice"},
    )
    await open_dispute(
        client,
        merchant_h,
        transaction_id="t2",
        claim={"cardholder_reason": "charged_twice"},
    )
    await open_dispute(client, other_h, transaction_id="t3")

    page = (await client.get("/disputes?limit=2", headers=merchant_h)).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert (await client.get("/disputes?state=won", headers=merchant_h)).json()["total"] == 0
    assert (await client.get("/disputes?state=open", headers=merchant_h)).json()["total"] == 3
    assert (await client.get("/disputes?network=mastercard", headers=merchant_h)).json()[
        "total"
    ] == 1
    assert (await client.get("/disputes?category=duplicate_processing", headers=merchant_h)).json()[
        "total"
    ] == 2
    assert (
        await client.get("/disputes?network=visa&category=duplicate_processing", headers=merchant_h)
    ).json()["total"] == 1
    assert (await client.get("/disputes?limit=1000", headers=merchant_h)).status_code == 422
    assert (await client.get("/disputes?state=bogus", headers=merchant_h)).status_code == 422

    everything = (await client.get("/disputes", headers=admin_h)).json()
    assert everything["total"] == 4
    mine = (await client.get("/auth/me", headers=merchant_h)).json()["merchant_id"]
    theirs = (await client.get("/auth/me", headers=other_h)).json()["merchant_id"]
    assert (await client.get(f"/disputes?merchant_id={mine}", headers=admin_h)).json()["total"] == 3
    # merchants cannot widen their scope with the admin-only filter
    assert (await client.get(f"/disputes?merchant_id={mine}", headers=other_h)).json()["total"] == 1
    assert (await client.get(f"/disputes?merchant_id={theirs}", headers=merchant_h)).json()[
        "total"
    ] == 3


async def test_mastercard_gets_no_ce3(client, merchant_h):
    d = await open_dispute(
        client, merchant_h, MC_PAN, claim={"cardholder_reason": "did_not_authorize"}
    )
    v = (await client.get(f"/disputes/{d['id']}/evidence/validate", headers=merchant_h)).json()
    assert d["reason_code"] == "4837" and not any(
        x["kind"] == "data_check" for x in v["satisfied"] + v["missing"]
    )


async def test_commit_failure_is_not_reported_as_success(client, merchant_h, monkeypatch):
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.main import app

    async def boom(self):
        raise RuntimeError("commit failed")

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
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error"}
