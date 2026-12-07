from fastapi import Depends, FastAPI

from app.api.deps import require_role
from app.models.enums import Role
from tests.conftest import make_user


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
