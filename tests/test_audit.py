import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.db.session import AsyncSessionLocal, engine
from app.models.models import AuditLog
from app.services.audit import audit
from tests.conftest import make_user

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
