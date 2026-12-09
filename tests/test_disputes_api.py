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
    upload,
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


async def test_unclassifiable_claim_is_flagged_for_manual_review_and_cannot_be_submitted(
    client, merchant_h, admin_h
):
    d = await open_dispute(
        client, merchant_h, claim={"cardholder_reason": "other", "notes": "weird"}
    )
    assert d["category"] is None and d["reason_code"] is None and d["needs_manual_review"] is True
    await upload(client, merchant_h, d["id"])
    r = await client.patch(
        f"/disputes/{d['id']}/state", json={"state": "under_review"}, headers=merchant_h
    )
    assert r.status_code == 409 and "manual classification" in r.json()["detail"]

    assert (
        await client.post(
            f"/disputes/{d['id']}/classify",
            json={"category": "product_not_received"},
            headers=merchant_h,
        )
    ).status_code == 403
    r = await client.post(
        f"/disputes/{d['id']}/classify",
        json={"category": "product_not_received"},
        headers=admin_h,
    )
    assert (
        r.status_code == 200
        and r.json()["reason_code"] == "13.1"
        and r.json()["needs_manual_review"] is False
    )
    assert (
        await client.patch(
            f"/disputes/{d['id']}/state",
            json={"state": "under_review"},
            headers=merchant_h,
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/disputes/{d['id']}/classify",
            json={"category": "late_presentment"},
            headers=admin_h,
        )
    ).status_code == 409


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


# --- read / list ----------------------------------------------------------------------------------------
async def test_get_returns_history_and_is_tenant_isolated(client, merchant_h, other_h, admin_h):
    d = await open_dispute(client, merchant_h)
    for call in (
        client.get(f"/disputes/{d['id']}", headers=other_h),
        client.get(f"/disputes/{d['id']}/evidence/validate", headers=other_h),
        client.patch(
            f"/disputes/{d['id']}/state",
            json={"state": "under_review"},
            headers=other_h,
        ),
        upload(client, other_h, d["id"]),
    ):
        assert (await call).status_code == 404
    assert (await client.get(f"/disputes/{d['id']}", headers=merchant_h)).json()["state_history"][
        0
    ]["to_state"] == "open"
    assert (await client.get(f"/disputes/{d['id']}", headers=admin_h)).status_code == 200
    assert (await client.get("/disputes/not-a-uuid", headers=merchant_h)).status_code == 422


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


# --- state transitions via PATCH ---------------------------------------------------------------------------
async def test_full_lifecycle_open_review_won(client, merchant_h, admin_h):
    d = await open_dispute(client, merchant_h)
    did = d["id"]
    r = await client.patch(
        f"/disputes/{did}/state", json={"state": "under_review"}, headers=merchant_h
    )
    assert r.status_code == 422  # hard block: nothing validated, nothing submitted
    detail = r.json()["detail"]
    assert (
        detail["validation"]["passed"] is False
        and detail["validation"]["missing"]
        and "No evidence" in detail["validation"]["summary"]
    )

    assert (
        await upload(client, merchant_h, did, "shipping_proof", "tracking.pdf")
    ).status_code == 201
    v = (await client.get(f"/disputes/{did}/evidence/validate", headers=merchant_h)).json()
    assert v["passed"] is True and v["satisfied"] and v["score"] >= 1

    r = await client.patch(
        f"/disputes/{did}/state",
        json={"state": "under_review", "reason": "see tracking"},
        headers=merchant_h,
    )
    assert r.status_code == 200 and r.json()["state"] == "under_review"
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "won"}, headers=merchant_h)
    ).status_code == 403
    r = await client.patch(
        f"/disputes/{did}/state",
        json={"state": "won", "reason": "issuer accepted"},
        headers=admin_h,
    )
    assert r.status_code == 200 and r.json()["state"] == "won" and r.json()["resolved_at"]
    hist = r.json()["state_history"]
    assert [h["to_state"] for h in hist] == ["open", "under_review", "won"] and hist[2][
        "reason"
    ] == "issuer accepted"

    for to in (
        "lost",
        "open",
        "under_review",
        "won",
    ):  # terminal: nothing moves any more, for anyone
        for h in (merchant_h, admin_h):
            assert (
                await client.patch(f"/disputes/{did}/state", json={"state": to}, headers=h)
            ).status_code in (403, 409)
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "lost"}, headers=admin_h)
    ).status_code == 409


async def test_invalid_transitions_and_bad_bodies(client, merchant_h, admin_h):
    did = (await open_dispute(client, merchant_h))["id"]
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "won"}, headers=admin_h)
    ).status_code == 409  # open -> won
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "open"}, headers=admin_h)
    ).status_code == 409
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "lost"}, headers=merchant_h)
    ).status_code == 409  # no open -> lost
    assert (
        await client.patch(f"/disputes/{did}/state", json={"state": "nope"}, headers=admin_h)
    ).status_code == 422
    assert (
        await client.patch(f"/disputes/{did}/state", json={}, headers=admin_h)
    ).status_code == 422
    assert (await client.get(f"/disputes/{did}", headers=admin_h)).json()["state"] == "open"


async def test_expired_deadline_blocks_submission(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    await upload(client, merchant_h, d["id"])
    async with AsyncSessionLocal() as db:
        await db.execute(text("update disputes set response_due_at = '2020-01-01 00:00:00'"))
        await db.commit()
    r = await client.patch(
        f"/disputes/{d['id']}/state", json={"state": "under_review"}, headers=merchant_h
    )
    assert r.status_code == 409 and "deadline" in r.json()["detail"]


async def test_visa_ce3_path_submits_without_documents(client, merchant_h):
    d = await open_dispute(
        client,
        merchant_h,
        claim={"cardholder_reason": "did_not_authorize"},
        transaction_date="2026-06-01",
        transaction_signals={"ip_address": "203.0.113.7", "device_id": "dev-1"},
    )
    did = d["id"]
    assert d["reason_code"] == "10.4"
    assert (
        await client.patch(
            f"/disputes/{did}/state", json={"state": "under_review"}, headers=merchant_h
        )
    ).status_code == 422
    priors = [
        {
            "transaction_id": "old1",
            "date": "2025-12-01",
            "ip_address": "203.0.113.7",
            "device_id": "dev-1",
        },
        {
            "transaction_id": "old2",
            "date": "2025-11-01",
            "ip_address": "203.0.113.7",
            "device_id": "dev-1",
        },
    ]
    assert (
        await client.put(
            f"/disputes/{did}/prior-transactions",
            json={"prior_transactions": priors},
            headers=merchant_h,
        )
    ).status_code == 200
    v = (await client.get(f"/disputes/{did}/evidence/validate", headers=merchant_h)).json()
    assert v["passed"] and "VISA_CE3_PRIOR_TXN_MATCH" in [x["code"] for x in v["satisfied"]]
    assert (
        await client.patch(
            f"/disputes/{did}/state", json={"state": "under_review"}, headers=merchant_h
        )
    ).json()["state"] == "under_review"
    r = await client.put(
        f"/disputes/{did}/prior-transactions",
        json={"prior_transactions": []},
        headers=merchant_h,
    )
    assert r.status_code == 409  # locked after submission


async def test_mastercard_gets_no_ce3(client, merchant_h):
    d = await open_dispute(
        client, merchant_h, MC_PAN, claim={"cardholder_reason": "did_not_authorize"}
    )
    v = (await client.get(f"/disputes/{d['id']}/evidence/validate", headers=merchant_h)).json()
    assert d["reason_code"] == "4837" and not any(
        x["kind"] == "data_check" for x in v["satisfied"] + v["missing"]
    )


@pytest.mark.skipif(
    __import__("app.core.config", fromlist=["settings"]).settings.DATABASE_URL.startswith("sqlite"),
    reason="needs row-level locking (PostgreSQL)",
)
async def test_concurrent_conflicting_transitions_only_one_wins(client, merchant_h):
    import asyncio

    did = (await open_dispute(client, merchant_h))["id"]
    await upload(client, merchant_h, did)
    results = await asyncio.gather(
        *[
            client.patch(
                f"/disputes/{did}/state",
                json={"state": "under_review"},
                headers=merchant_h,
            )
            for _ in range(5)
        ]
    )
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409, 409]
    assert (
        len((await client.get(f"/disputes/{did}", headers=merchant_h)).json()["state_history"]) == 2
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
