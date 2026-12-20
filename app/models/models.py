import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    String,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.audit_triggers import AUDIT_LOG_IMMUTABLE_DDL
from app.db.base import Base
from app.models.enums import (
    Role,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(dt: datetime) -> datetime:
    """Normalise a datetime that may have lost its tzinfo (e.g. SQLite) to aware UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _enum(e: type, name: str) -> Enum:
    # VARCHAR holding the enum *value* guarded by a named CHECK constraint (ck_<table>_<name>).
    # Deliberately not a native PG enum: those are painful to migrate.
    return Enum(
        e,
        name=name,
        native_enum=False,
        length=40,
        create_constraint=True,
        values_callable=lambda x: [m.value for m in x],
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Merchant(Base, TimestampMixin):
    __tablename__ = "merchants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    # Reference (e.g. secrets-manager path) to this merchant's API credentials. Never the secret itself.
    api_credentials_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role = 'admin' OR merchant_id IS NOT NULL",
            name="merchant_users_belong_to_a_merchant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    merchant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("merchants.id"), nullable=True, index=True
    )
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(128))
    role: Mapped[Role] = mapped_column(_enum(Role, "role"), default=Role.MERCHANT_USER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    merchant: Mapped[Merchant | None] = relationship(lazy="joined")


class AuditLog(Base):
    """Append-only security audit trail. Must never contain PANs or secrets.

    Immutability is enforced in the database (trigger, see app/db/audit_triggers.py), not just by
    convention, and the application DB role should additionally have no UPDATE/DELETE grant.
    """

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(64), index=True)
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# metadata.create_all() (used by tests / quick local setups) installs the immutability trigger too;
# Alembic migrations create it explicitly.
for _ddl in AUDIT_LOG_IMMUTABLE_DDL:
    event.listen(AuditLog.__table__, "after_create", _ddl.execute_if(dialect="postgresql"))

__all__ = [
    "AuditLog",
    "Merchant",
    "User",
]
