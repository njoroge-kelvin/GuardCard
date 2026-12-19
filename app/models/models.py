import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ClaimType, DisputeStatus, EvidenceCategory, Network, Role


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(dt: datetime) -> datetime:
    """Normalise a datetime that may have lost its tzinfo (e.g. SQLite) to aware UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _enum(e: type) -> Enum:
    # Stored as VARCHAR holding the enum *value* (no native PG enum: those are painful to migrate).
    return Enum(e, native_enum=False, length=40, values_callable=lambda x: [m.value for m in x])


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(128))
    role: Mapped[Role] = mapped_column(_enum(Role), default=Role.MERCHANT)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Card(Base, TimestampMixin):
    """A tokenised card. The PAN exists only inside the AES-256-GCM envelope."""

    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("owner_id", "fingerprint", name="uq_cards_owner_fingerprint"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))  # HMAC-SHA256(PAN)
    brand: Mapped[str] = mapped_column(String(20))
    last4: Mapped[str] = mapped_column(String(4))

    enc_key_id: Mapped[str] = mapped_column(String(64), index=True)
    enc_wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    enc_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    enc_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class Dispute(Base, TimestampMixin):
    __tablename__ = "disputes"
    __table_args__ = (
        Index("ix_disputes_owner_id_status", "owner_id", "status"),
        UniqueConstraint("owner_id", "transaction_id", name="uq_disputes_owner_transaction"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    card_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cards.id"), index=True)

    network: Mapped[Network] = mapped_column(_enum(Network))
    claim_type: Mapped[ClaimType] = mapped_column(_enum(ClaimType))
    reason_code: Mapped[str] = mapped_column(String(10))
    reason_title: Mapped[str] = mapped_column(String(120))

    transaction_id: Mapped[str] = mapped_column(String(64))
    transaction_date: Mapped[date] = mapped_column(Date)
    amount_minor: Mapped[int] = mapped_column(BigInteger)  # minor units, e.g. cents
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ip_address, device_id, account_id, shipping_address, is_physical_goods
    transaction_signals: Mapped[dict] = mapped_column(JSON, default=dict)
    # [{transaction_id, date, ip_address, device_id, account_id, shipping_address, undisputed}]
    prior_transactions: Mapped[list] = mapped_column(JSON, default=list)

    status: Mapped[DisputeStatus] = mapped_column(_enum(DisputeStatus), default=DisputeStatus.OPEN, index=True)
    response_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    card: Mapped[Card] = relationship(lazy="joined")
    events: Mapped[list["DisputeEvent"]] = relationship(
        back_populates="dispute", order_by="DisputeEvent.created_at", lazy="selectin"
    )
    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="dispute", order_by="Evidence.created_at", lazy="selectin"
    )


class DisputeEvent(Base):
    """Append-only history of every state transition."""

    __tablename__ = "dispute_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dispute_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("disputes.id"), index=True)
    from_status: Mapped[DisputeStatus | None] = mapped_column(_enum(DisputeStatus), nullable=True)
    to_status: Mapped[DisputeStatus] = mapped_column(_enum(DisputeStatus))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped[Dispute] = relationship(back_populates="events")


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("dispute_id", "sha256", name="uq_evidence_dispute_sha256"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dispute_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("disputes.id"), index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    category: Mapped[EvidenceCategory] = mapped_column(_enum(EvidenceCategory))
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))  # of the plaintext, for integrity + dedupe
    storage_key: Mapped[str] = mapped_column(String(128), unique=True)  # opaque, never user-derived

    enc_key_id: Mapped[str] = mapped_column(String(64), index=True)
    enc_wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    enc_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped[Dispute] = relationship(back_populates="evidence")


class AuditLog(Base):
    """Append-only security audit trail. Must never contain PANs or secrets."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    resource_type: Mapped[str] = mapped_column(String(32))
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


__all__ = ["AuditLog", "Card", "Dispute", "DisputeEvent", "Evidence", "User"]
