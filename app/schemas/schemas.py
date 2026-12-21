import uuid
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
)

from app.models.enums import (
    CardholderReason,
    DisputeCategory,
    DisputeState,
    EvidenceCategory,
    Network,
    Role,
)


class _Strict(BaseModel):
    # Unknown fields are rejected -- notably this is what turns a stray "cvv" into a 422
    # instead of silently accepting sensitive authentication data, and blocks mass assignment.
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---------------------------------------------------------------------------------
class RegisterRequest(_Strict):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    merchant_name: str = Field(min_length=1, max_length=200)


class UserOut(_Out):
    id: uuid.UUID
    email: EmailStr
    role: Role
    merchant_id: uuid.UUID | None
    is_active: bool
    created_at: datetime


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds")


class RefreshRequest(_Strict):
    refresh_token: str


class UserUpdate(_Strict):
    role: Role | None = None
    is_active: bool | None = None


# --- tokens ---------------------------------------------------------------------------------
class TokenizeRequest(_Strict):
    pan: str = Field(min_length=13, max_length=23, repr=False)  # allows spaces/dashes
    exp_month: int = Field(ge=1, le=12)
    exp_year: int = Field(ge=2000, le=2100)


class CardTokenOut(_Out):
    token: str
    brand: str
    bin: str
    last4: str
    created_at: datetime


# --- disputes -------------------------------------------------------------------------------
class ClaimIn(_Strict):
    """What the cardholder claimed. The classifier turns this into a dispute category."""

    cardholder_reason: CardholderReason
    card_present: bool | None = Field(default=None, description="Was the card physically present?")
    chip_read: bool | None = Field(
        default=None, description="Was the chip read (EMV) for a card-present sale?"
    )
    notes: str | None = Field(default=None, max_length=2000)


class TransactionSignals(_Strict):
    ip_address: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=128)
    account_id: str | None = Field(default=None, max_length=128)
    shipping_address: str | None = Field(default=None, max_length=500)
    is_physical_goods: bool = False


class DisputeCreate(_Strict):
    card_token: str = Field(max_length=64)
    transaction_id: Annotated[
        str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)
    ]
    transaction_date: date
    amount_minor: int = Field(gt=0, le=10**12, description="Amount in minor units (e.g. cents)")
    currency: Annotated[
        str,
        StringConstraints(min_length=3, max_length=3, to_upper=True, pattern=r"^[A-Za-z]{3}$"),
    ]
    claim: ClaimIn
    description: str | None = Field(default=None, max_length=2000)
    transaction_signals: TransactionSignals = Field(default_factory=TransactionSignals)

    @field_validator("transaction_date")
    @classmethod
    def _not_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("transaction_date cannot be in the future")
        return v


class PriorTransaction(_Strict):
    transaction_id: Annotated[
        str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)
    ]
    date: date
    ip_address: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=128)
    account_id: str | None = Field(default=None, max_length=128)
    shipping_address: str | None = Field(default=None, max_length=500)
    undisputed: bool = True


class PriorTransactionsIn(_Strict):
    prior_transactions: list[PriorTransaction] = Field(max_length=25)


class EvidenceOut(_Out):
    id: uuid.UUID
    category: EvidenceCategory
    original_filename: str
    file_type: str
    size_bytes: int
    file_hash: str
    uploaded_at: datetime


class StateHistoryOut(_Out):
    id: uuid.UUID
    from_state: DisputeState | None
    to_state: DisputeState
    actor_id: uuid.UUID
    reason: str | None
    created_at: datetime


class DisputeOut(_Out):
    id: uuid.UUID
    merchant_id: uuid.UUID
    card_token: str
    card_last4: str
    network: Network
    category: DisputeCategory | None
    reason_code: str | None
    reason_description: str | None
    needs_manual_review: bool
    claim: dict[str, Any]
    transaction_id: str
    transaction_date: date
    amount_minor: int
    currency: str
    description: str | None
    transaction_signals: dict[str, Any]
    prior_transactions: list[Any]
    state: DisputeState
    response_due_at: datetime
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    evidence: list[EvidenceOut]
    state_history: list[StateHistoryOut]


class DisputeSummary(_Out):
    id: uuid.UUID
    merchant_id: uuid.UUID
    network: Network
    category: DisputeCategory | None
    needs_manual_review: bool
    amount_minor: int
    currency: str
    state: DisputeState
    response_due_at: datetime
    created_at: datetime


class DisputePage(BaseModel):
    items: list[DisputeSummary]
    total: int
    limit: int
    offset: int


class StateChange(_Strict):
    state: DisputeState = Field(
        description="Target state. Allowed: under_review (submit), won / lost (admin)."
    )
    reason: str | None = Field(default=None, max_length=1000)


class ClassifyIn(_Strict):
    category: DisputeCategory
    note: str | None = Field(default=None, max_length=1000)


# --- evidence validation ----------------------------------------------------------------------
class RequirementOut(BaseModel):
    code: str
    description: str
    category: str
    kind: str
    weight: int
    satisfied: bool
    detail: str


class ValidationOut(BaseModel):
    passed: bool
    score: int
    max_score: int
    summary: str
    satisfied: list[RequirementOut]
    missing: list[RequirementOut]


# --- reason codes / requirements ----------------------------------------------------------------
class ReasonCodeOut(_Out):
    id: uuid.UUID
    network: Network
    code: str
    description: str
    category: str
    required_evidence_hint: str | None
    is_active: bool


class ReasonCodeCreate(_Strict):
    network: Network
    code: str = Field(min_length=1, max_length=10)
    description: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=60)
    required_evidence_hint: str | None = Field(default=None, max_length=2000)


class ReasonCodeUpdate(_Strict):
    description: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=60)
    required_evidence_hint: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class MappingIn(_Strict):
    network: Network
    dispute_category: DisputeCategory
    reason_code: str = Field(description="Code to map to, e.g. '10.4'")


class ResolvedReasonCodeOut(BaseModel):
    reason_code: ReasonCodeOut | None
    needs_manual_review: bool
    note: str | None
    checklist_codes: list[str]


class EvidenceRequirementOut(_Out):
    code: str
    description: str
    network: Network
    category: str
    weight: int
    kind: str
    evidence_category: EvidenceCategory | None
    check_name: str | None
    reason_code: str | None
    dispute_category: DisputeCategory | None
    is_active: bool


class KeyRotationOut(BaseModel):
    card_tokens: int
    evidence: int
    remaining_on_old_keys: int
