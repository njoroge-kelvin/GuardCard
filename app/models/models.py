import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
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
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.audit_triggers import AUDIT_LOG_IMMUTABLE_DDL
from app.db.base import Base
from app.models.enums import (
    DisputeCategory,
    DisputeState,
    EvidenceCategory,
    Network,
    RequirementKind,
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


class CardToken(Base, TimestampMixin):
    """A tokenised card. The PAN exists only inside the AES-256-GCM envelope (enc_* columns)."""

    __tablename__ = "card_tokens"
    __table_args__ = (
        UniqueConstraint("merchant_id", "fingerprint", name="uq_card_tokens_merchant_fingerprint"),
        {
            "comment": "Tokenised cards. NO column holding a raw PAN (or CVV/CVC) may ever be added to this "
            "table: the PAN lives only inside the encrypted envelope (enc_*). Enforced by code review "
            "and by tests/test_api.py::test_no_plaintext_pan_anywhere_at_rest."
        },
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    merchant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("merchants.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(
        String(64), comment="HMAC-SHA256(PAN) for duplicate detection"
    )
    brand: Mapped[str] = mapped_column(String(20))
    bin: Mapped[str] = mapped_column(
        String(6), comment="First 6 digits (PCI DSS permits BIN + last 4)"
    )
    last4: Mapped[str] = mapped_column(String(4))

    enc_key_id: Mapped[str] = mapped_column(
        String(64), index=True, comment="key version that wrapped the data key"
    )
    enc_wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    enc_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    enc_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, comment="AES-256-GCM(PAN + expiry)")


class ReasonCode(Base):
    __tablename__ = "reason_codes"
    __table_args__ = (UniqueConstraint("network", "code", name="uq_reason_codes_network_code"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    network: Mapped[Network] = mapped_column(_enum(Network, "network"))
    code: Mapped[str] = mapped_column(String(10))
    description: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(60))
    required_evidence_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ReasonCodeMapping(Base):
    """(network, dispute category) -> reason code. The reason-code engine's lookup table."""

    __tablename__ = "reason_code_mappings"
    __table_args__ = (
        UniqueConstraint(
            "network",
            "dispute_category",
            name="uq_reason_code_mappings_network_category",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    network: Mapped[Network] = mapped_column(_enum(Network, "network"))
    dispute_category: Mapped[DisputeCategory] = mapped_column(
        _enum(DisputeCategory, "dispute_category")
    )
    reason_code_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reason_codes.id"), index=True)

    reason_code: Mapped[ReasonCode] = relationship(lazy="joined")


class EvidenceRequirement(Base):
    """One line of a network evidence checklist (incl. Compelling Evidence 3.0 baseline).

    Legal/compliance must sign off on the exact wording and thresholds before production use.
    """

    __tablename__ = "evidence_requirements"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(Text)
    network: Mapped[Network] = mapped_column(_enum(Network, "network"))
    category: Mapped[str] = mapped_column(
        String(60)
    )  # e.g. prior_history, device_fingerprint, delivery
    weight: Mapped[int] = mapped_column(Integer, default=1)
    kind: Mapped[RequirementKind] = mapped_column(_enum(RequirementKind, "kind"))
    evidence_category: Mapped[EvidenceCategory | None] = mapped_column(
        _enum(EvidenceCategory, "evidence_category"), nullable=True
    )  # for kind=document
    check_name: Mapped[str | None] = mapped_column(String(60), nullable=True)  # for kind=data_check
    # Scope: only applies to disputes with this reason code / category (NULL = any).
    reason_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    dispute_category: Mapped[DisputeCategory | None] = mapped_column(
        _enum(DisputeCategory, "dispute_category"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Dispute(Base, TimestampMixin):
    __tablename__ = "disputes"
    __table_args__ = (
        Index("ix_disputes_merchant_id_state", "merchant_id", "state"),
        UniqueConstraint("merchant_id", "transaction_id", name="uq_disputes_merchant_transaction"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    merchant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("merchants.id"), index=True)
    card_token_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("card_tokens.id"), index=True)

    network: Mapped[Network] = mapped_column(_enum(Network, "network"))
    # NULL category / reason code + needs_manual_review: the classifier or reason-code engine could not
    # decide. An administrator must classify the dispute before it can be submitted.
    category: Mapped[DisputeCategory | None] = mapped_column(
        _enum(DisputeCategory, "category"), nullable=True, index=True
    )
    reason_code_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("reason_codes.id"), nullable=True
    )
    needs_manual_review: Mapped[bool] = mapped_column(Boolean, default=False)
    # {cardholder_reason, card_present, chip_read, notes} as submitted by the merchant
    claim: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    transaction_id: Mapped[str] = mapped_column(String(64))
    transaction_date: Mapped[date] = mapped_column(Date)
    amount_minor: Mapped[int] = mapped_column(BigInteger)  # minor units (cents), avoids float money
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ip_address, device_id, account_id, shipping_address, is_physical_goods
    transaction_signals: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # [{transaction_id, date, ip_address, device_id, account_id, shipping_address, undisputed}]
    prior_transactions: Mapped[list[Any]] = mapped_column(JSON, default=list)

    state: Mapped[DisputeState] = mapped_column(
        _enum(DisputeState, "state"), default=DisputeState.OPEN, index=True
    )
    response_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    card_token: Mapped[CardToken] = relationship(lazy="joined")
    reason_code: Mapped[ReasonCode | None] = relationship(lazy="joined")
    state_history: Mapped[list["DisputeStateHistory"]] = relationship(
        back_populates="dispute",
        order_by="DisputeStateHistory.created_at",
        lazy="selectin",
    )
    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="dispute", order_by="Evidence.uploaded_at", lazy="selectin"
    )


class DisputeStateHistory(Base):
    """Append-only history of every state transition (the dispute audit trail)."""

    __tablename__ = "dispute_state_history"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dispute_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("disputes.id"), index=True)
    from_state: Mapped[DisputeState | None] = mapped_column(
        _enum(DisputeState, "from_state"), nullable=True
    )
    to_state: Mapped[DisputeState] = mapped_column(_enum(DisputeState, "to_state"))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped[Dispute] = relationship(back_populates="state_history")


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("dispute_id", "file_hash", name="uq_evidence_dispute_file_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dispute_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("disputes.id"), index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    category: Mapped[EvidenceCategory] = mapped_column(_enum(EvidenceCategory, "category"))
    original_filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(
        String(100), comment="MIME type detected from content, not client-declared"
    )
    size_bytes: Mapped[int] = mapped_column(Integer)
    file_hash: Mapped[str] = mapped_column(String(64), comment="SHA-256 of the plaintext file")
    storage_key: Mapped[str] = mapped_column(String(128), unique=True)  # opaque, never user-derived

    enc_key_id: Mapped[str] = mapped_column(String(64), index=True)
    enc_wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    enc_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped[Dispute] = relationship(back_populates="evidence")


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
    "CardToken",
    "Dispute",
    "DisputeStateHistory",
    "Evidence",
    "EvidenceRequirement",
    "Merchant",
    "ReasonCode",
    "ReasonCodeMapping",
    "User",
]
