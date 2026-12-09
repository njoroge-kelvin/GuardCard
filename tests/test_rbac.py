import pytest
from fastapi import Depends, FastAPI

from app.api.deps import require_role
from app.models.enums import Role
from tests.conftest import make_user, open_dispute


async def test_unauthenticated_requests_are_rejected(client):
    for method, path in [
        ("get", "/disputes"),
        ("get", "/tokens"),
        ("get", "/auth/me"),
        ("get", "/reason-codes"),
        ("post", "/admin/rotate-keys"),
        ("post", "/tokenize"),
    ]:
        assert (await getattr(client, method)(path)).status_code == 401, path
    assert (
        await client.get("/disputes", headers={"Authorization": "Bearer garbage"})
    ).status_code == 401
    assert (await client.get("/health")).status_code == 200


async def test_admin_only_endpoints_reject_merchant_users(client, merchant_h, admin_h):
    calls = [
        ("post", "/admin/rotate-keys", {}),
        (
            "patch",
            "/admin/users/00000000-0000-0000-0000-000000000000",
            {"is_active": False},
        ),
        (
            "post",
            "/reason-codes",
            {
                "network": "visa",
                "code": "99.9",
                "description": "x",
                "category": "Fraud",
            },
        ),
        (
            "put",
            "/reason-codes/mappings",
            {
                "network": "visa",
                "dispute_category": "late_presentment",
                "reason_code": "12.1",
            },
        ),
    ]
    for method, path, body in calls:
        assert (
            await getattr(client, method)(path, json=body, headers=merchant_h)
        ).status_code == 403, path
        assert (
            await getattr(client, method)(path, json=body, headers=admin_h)
        ).status_code != 403, path


async def test_merchant_users_cannot_decide_outcomes_but_admins_can(client, merchant_h, admin_h):
    from tests.conftest import upload

    d = await open_dispute(client, merchant_h)
    await upload(client, merchant_h, d["id"])
    assert (
        await client.patch(
            f"/disputes/{d['id']}/state",
            json={"state": "under_review"},
            headers=merchant_h,
        )
    ).status_code == 200
    assert (
        await client.patch(f"/disputes/{d['id']}/state", json={"state": "won"}, headers=merchant_h)
    ).status_code == 403
    assert (
        await client.patch(f"/disputes/{d['id']}/state", json={"state": "won"}, headers=admin_h)
    ).status_code == 200


async def test_admin_without_merchant_cannot_use_merchant_only_actions(client, admin_h):
    assert (
        await client.post(
            "/tokenize",
            json={"pan": "4111111111111111", "exp_month": 1, "exp_year": 2099},
            headers=admin_h,
        )
    ).status_code == 403


async def test_require_role_factory_allows_listed_roles_only():
    from httpx import ASGITransport, AsyncClient

    from app.core.security import create_access_token

    mini = FastAPI()

    @mini.get("/either", dependencies=[Depends(require_role(Role.ADMIN, Role.MERCHANT_USER))])
    async def either():
        return {"ok": True}

    @mini.get("/admin", dependencies=[Depends(require_role(Role.ADMIN))])
    async def admin_only():
        return {"ok": True}

    admin, _ = await make_user("ra@example.com", Role.ADMIN)
    merchant, _ = await make_user("rm@example.com")
    async with AsyncClient(transport=ASGITransport(app=mini), base_url="http://t") as c:

        def h(u):
            return {"Authorization": f"Bearer {create_access_token(str(u.id), u.role.value)}"}

        assert (await c.get("/either", headers=h(merchant))).status_code == 200
        assert (await c.get("/admin", headers=h(merchant))).status_code == 403
        assert (await c.get("/admin", headers=h(admin))).status_code == 200


@pytest.mark.parametrize("role", list(Role))
def test_every_role_is_known_to_the_transition_table(role):
    from app.services.state_machine import TRANSITION_ROLES

    assert any(role in roles for roles in TRANSITION_ROLES.values())


async def test_admin_can_change_roles_and_deactivate_users_with_guards(client, admin_h):
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.models.models import AuditLog

    user, uh = await make_user("target@example.com")
    r = await client.patch(f"/admin/users/{user.id}", json={"is_active": False}, headers=admin_h)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (
        await client.get("/auth/me", headers=uh)
    ).status_code == 401  # deactivated -> token stops working

    r = await client.patch(f"/admin/users/{user.id}", json={"role": "admin"}, headers=admin_h)
    assert r.status_code == 200 and r.json()["role"] == "admin"

    me = (await client.get("/auth/me", headers=admin_h)).json()
    assert (
        await client.patch(f"/admin/users/{me['id']}", json={"is_active": False}, headers=admin_h)
    ).status_code == 409
    assert (
        await client.patch(
            f"/admin/users/{me['id']}", json={"role": "merchant_user"}, headers=admin_h
        )
    ).status_code == 409
    assert (
        await client.patch(f"/admin/users/{me['id']}", json={"bogus": 1}, headers=admin_h)
    ).status_code == 422

    async with AsyncSessionLocal() as db:
        actions = [a for (a,) in (await db.execute(select(AuditLog.action))).all()]
    assert actions.count("user.update") == 2  # role change + deactivation are audited
