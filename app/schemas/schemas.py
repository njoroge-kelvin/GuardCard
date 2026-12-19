import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.models.enums import ClaimType, DisputeStatus, EvidenceCategory, Network, Role


class _Strict(BaseModel):
    # Unknown fields are rejected -- notably this is what turns a stray "cvv" into a 422
    # instead of silently accepting sensitive authentication data.
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---------------------------------------------------------------------
class RegisterRequest(_Strict):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class UserOut(_Out):
    id: uuid.UUID
    email: EmailStr
    role: Role
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- cards ----------------------------------------------------------------------
class TokenizeRequest(_Strict):
    pan: str = Field(min_length=13, max_length=23, repr=False)  # allows spaces/dashes
    exp_month: int = Field(ge=1, le=12)
    exp_year: int = Field(ge=2000, le=2100)


class CardOut(_Out):
    token: str
    brand: str
    last4: str
    created_at: datetime


# --- disputes ---------------------------------------------------------------------
class TransactionSignals(_Strict):
    ip_address: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=128)
    account_id: str | None = Field(default=None, max_length=128)
    shipping_address: str | None = Field(default=None, max_length=500)
    is_physical_goods: bool = False


class DisputeCreate(_Strict):
    card_token: str = Field(max_length=64)
    transaction_id: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
    transaction_date: date
    amount_minor: int = Field(gt=0, le=10**12)
    currency: Annotated[str, StringConstraints(min_length=3, max_length=3, to_upper=True, pattern=r"^[A-Za-z]{3}$")]
    claim_type: ClaimType
    description: str | None = Field(default=None, max_length=2000)
    transaction_signals: TransactionSignals = Field(default_factory=TransactionSignals)

    @field_validator("transaction_date")
    @classmethod
    def _not_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("transaction_date cannot be in the future")
        return v


class PriorTransaction(_Strict):
    transaction_id: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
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
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class EventOut(_Out):
    id: uuid.UUID
    from_status: DisputeStatus | None
    to_status: DisputeStatus
    actor_id: uuid.UUID
    note: str | None
    created_at: datetime


class DisputeOut(_Out):
    id: uuid.UUID
    owner_id: uuid.UUID
    card_token: str
    card_last4: str
    network: Network
    claim_type: ClaimType
    reason_code: str
    reason_title: str
    transaction_id: str
    transaction_date: date
    amount_minor: int
    currency: str
    description: str | None
    transaction_signals: dict
    prior_transactions: list
    status: DisputeStatus
    response_due_at: datetime
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    evidence: list[EvidenceOut]
    events: list[EventOut]


class DisputeSummary(_Out):
    id: uuid.UUID
    network: Network
    reason_code: str
    claim_type: ClaimType
    amount_minor: int
    currency: str
    status: DisputeStatus
    response_due_at: datetime
    created_at: datetime


class DisputePage(BaseModel):
    items: list[DisputeSummary]
    total: int
    limit: int
    offset: int


class NoteIn(_Strict):
    note: str | None = Field(default=None, max_length=1000)


class ResolveIn(_Strict):
    outcome: Annotated[DisputeStatus, Field(description="won or lost")]
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("outcome")
    @classmethod
    def _terminal(cls, v: DisputeStatus) -> DisputeStatus:
        if v not in (DisputeStatus.WON, DisputeStatus.LOST):
            raise ValueError("outcome must be 'won' or 'lost'")
        return v


class CheckOut(BaseModel):
    rule: str
    passed: bool
    detail: str


class ValidationOut(BaseModel):
    ready: bool
    documentary: CheckOut
    compelling_evidence_3_0: dict


class ReasonCodeOut(BaseModel):
    network: Network
    code: str
    title: str
    category: str
