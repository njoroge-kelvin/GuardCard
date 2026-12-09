import json

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.db.session import AsyncSessionLocal, engine
from app.models.models import AuditLog
from app.services.audit import audit
from tests.conftest import PASSWORD, make_user, open_dispute, upload

needs_pg = pytest.mark.skipif(
    settings.DATABASE_URL.startswith("sqlite"),
    reason="trigger/grants are PostgreSQL features",
)


async def _actions() -> list[str]:
    async with AsyncSessionLocal() as db:
        return [a for (a,) in (await db.execute(select(AuditLog.action))).all()]


async def test_audit_row_shape():
    user, _ = await make_user("a@example.com")
    async with AsyncSessionLocal() as db:
        audit(db, user, "test.action", "thing", "123", note="hello")
        await db.commit()
        row = (await db.execute(select(AuditLog))).scalar_one()
    assert (row.actor_id, row.action, row.target_type, row.target_id, row.detail) == (
        user.id,
        "test.action",
        "thing",
        "123",
        {"note": "hello"},
    )
    assert row.timestamp is not None


@needs_pg
async def test_audit_log_is_append_only_in_the_database():
    user, _ = await make_user("a@example.com")
    async with AsyncSessionLocal() as db:
        audit(db, user, "test.action", "thing", "1")
        await db.commit()
    for stmt in (
        "update audit_log set action = 'tampered'",
        "delete from audit_log",
        "truncate audit_log",
    ):
        async with engine.begin() as conn:
            with pytest.raises(DBAPIError, match="append-only"):
                await conn.execute(text(stmt))
    assert await _actions() == ["test.action"]


async def test_every_sensitive_action_writes_an_audit_row(client, admin_h):
    """#24: register, login (ok/failed), refresh, tokenize, detokenize, prior-txns, upload, download, transitions,
    classification, reason-code admin, role change, key rotation, dispute creation."""
    from app.services import tokenizer_engine as tk

    r = await client.post(
        "/auth/register",
        json={"email": "m@example.com", "password": PASSWORD, "merchant_name": "M"},
    )
    assert r.status_code == 201
    await client.post(
        "/auth/login",
        data={"username": "m@example.com", "password": "wrong password!!"},
    )
    pair = (
        await client.post("/auth/login", data={"username": "m@example.com", "password": PASSWORD})
    ).json()
    await client.post("/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    h = {"Authorization": f"Bearer {pair['access_token']}"}

    d = await open_dispute(client, h)
    await client.put(
        f"/disputes/{d['id']}/prior-transactions",
        json={"prior_transactions": []},
        headers=h,
    )
    ev = (await upload(client, h, d["id"])).json()
    await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=h)
    await client.patch(f"/disputes/{d['id']}/state", json={"state": "under_review"}, headers=h)
    d2 = await open_dispute(client, h, transaction_id="t2", claim={"cardholder_reason": "other"})
    await client.post(
        f"/disputes/{d2['id']}/classify",
        json={"category": "late_presentment"},
        headers=admin_h,
    )
    me = (await client.get("/auth/me", headers=h)).json()
    await client.patch(f"/admin/users/{me['id']}", json={"is_active": True}, headers=admin_h)
    await client.post(
        "/reason-codes",
        json={
            "network": "visa",
            "code": "99.9",
            "description": "x",
            "category": "Fraud",
        },
        headers=admin_h,
    )
    await client.put(
        "/reason-codes/mappings",
        json={
            "network": "visa",
            "dispute_category": "late_presentment",
            "reason_code": "12.1",
        },
        headers=admin_h,
    )
    await client.post("/admin/rotate-keys", headers=admin_h)

    async with AsyncSessionLocal() as db:
        from app.models.models import CardToken

        card = (await db.execute(select(CardToken))).scalars().first()
        actor = (await make_user("svc@example.com", merchant_id=card.merchant_id))[0]
        tk.detokenize(db, card, actor, "audit completeness test")
        await db.commit()

    got = set(await _actions())
    expected = {
        "user.register",
        "auth.login",
        "auth.login_failed",
        "auth.refresh",
        "card.tokenize",
        "card.detokenize",
        "dispute.create",
        "dispute.prior_transactions",
        "evidence.upload",
        "evidence.download",
        "dispute.transition",
        "dispute.classify",
        "user.update",
        "reason_code.create",
        "reason_code.map",
        "keys.rotate",
    }
    assert expected <= got, f"missing audit actions: {expected - got}"
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
    assert all(r.timestamp is not None and r.action for r in rows)
    blob = json.dumps([r.detail for r in rows]) + " ".join(r.target_id or "" for r in rows)
    assert "4111111111111111" not in blob and PASSWORD not in blob and "tok_" not in blob


async def test_failed_requests_do_not_leave_audit_rows_for_actions_that_didnt_happen(
    client, merchant_h
):
    await client.post(
        "/tokenize",
        json={"pan": "4111111111111112", "exp_month": 1, "exp_year": 2099},
        headers=merchant_h,
    )
    assert "card.tokenize" not in await _actions()
