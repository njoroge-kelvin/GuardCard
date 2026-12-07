import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import AsyncSessionLocal
from app.models.enums import Role
from app.models.models import Merchant, User
from tests.conftest import PASSWORD


async def test_register_creates_merchant_and_merchant_user(client):
    r = await client.post(
        "/auth/register",
        json={
            "email": "New@Example.com",
            "password": PASSWORD,
            "merchant_name": "Acme Ltd",
        },
    )
    assert r.status_code == 201
    body = r.json()
    assert (
        body["role"] == "merchant_user"
        and body["email"] == "new@example.com"
        and body["merchant_id"]
    )
    assert "password" not in r.text and "hashed" not in r.text
    async with AsyncSessionLocal() as db:
        m = (await db.execute(select(Merchant))).scalar_one()
        assert m.name == "Acme Ltd" and str(m.id) == body["merchant_id"]


async def test_register_rejects_duplicates_weak_passwords_and_privilege_escalation(
    client,
):
    body = {"email": "a@example.com", "password": PASSWORD, "merchant_name": "A"}
    assert (await client.post("/auth/register", json=body)).status_code == 201
    assert (await client.post("/auth/register", json=body)).status_code == 409
    assert (
        await client.post(
            "/auth/register",
            json={**body, "email": "b@example.com", "password": "short"},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/auth/register", json={**body, "email": "c@example.com", "role": "admin"}
        )
    ).status_code == 422
    assert (
        await client.post(
            "/auth/register",
            json={**body, "email": "d@example.com", "merchant_name": ""},
        )
    ).status_code == 422
    async with (
        AsyncSessionLocal() as db
    ):  # the failed duplicate must not leave an orphan merchant behind
        assert len((await db.execute(select(Merchant))).scalars().all()) == 1


async def test_database_forbids_merchant_users_without_a_merchant():
    async with AsyncSessionLocal() as db:
        db.add(
            User(
                email="x@example.com",
                hashed_password="h",
                role=Role.MERCHANT_USER,
                merchant_id=None,
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_admins_have_no_merchant_and_unique_emails():
    async with AsyncSessionLocal() as db:
        db.add(User(email="adm@example.com", hashed_password="h", role=Role.ADMIN))
        await db.commit()
        db.add(User(email="adm@example.com", hashed_password="h", role=Role.ADMIN))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_role_column_rejects_unknown_values():
    async with AsyncSessionLocal() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                text(
                    "insert into users (id, email, hashed_password, role, is_active, created_at, updated_at) "
                    "values ('11111111111111111111111111111111', 'z@example.com', 'h', 'superuser', 1, '2026-01-01', '2026-01-01')"
                    if str(db.bind.url).startswith("sqlite")
                    else "insert into users (id, email, hashed_password, role, is_active, created_at, updated_at) "
                    "values (gen_random_uuid(), 'z@example.com', 'h', 'superuser', true, now(), now())"
                )
            )


async def test_merchant_users_share_their_merchants_data(client):
    """Two users of one merchant see the same tokens; another merchant's users don't."""
    from tests.conftest import make_user, tokenize

    u1, h1 = await make_user("u1@example.com")
    _, h2 = await make_user("u2@example.com", merchant_id=u1.merchant_id)
    _, h3 = await make_user("u3@example.com")
    token = await tokenize(client, h1)
    assert (await client.get(f"/tokens/{token}", headers=h2)).status_code == 200
    assert (await client.get(f"/tokens/{token}", headers=h3)).status_code == 404
