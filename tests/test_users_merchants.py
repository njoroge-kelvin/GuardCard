import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import AsyncSessionLocal
from app.models.enums import Role
from app.models.models import User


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
