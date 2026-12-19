import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, AdminUser, CurrentUser, load_dispute
from app.core.config import settings
from app.core.crypto import CryptoError
from app.models.enums import DisputeStatus, EvidenceCategory, Network, Role
from app.models.models import Dispute, DisputeEvent, Evidence, as_utc
from app.schemas.schemas import (
    DisputeCreate,
    DisputeOut,
    DisputePage,
    DisputeSummary,
    EvidenceOut,
    NoteIn,
    PriorTransactionsIn,
    ResolveIn,
    ValidationOut,
)
from app.services import evidence as evidence_service
from app.services import tokenizer
from app.services.audit import audit
from app.services.compelling_evidence import ValidationReport, validate_defence
from app.services.reason_codes import resolve_reason_code
from app.services.state_machine import InvalidTransition, TransitionForbidden, apply_transition
from app.services.storage import StorageError

router = APIRouter()


def _out(d: Dispute) -> DisputeOut:
    return DisputeOut(
        **{f: getattr(d, f) for f in DisputeOut.model_fields if f not in ("card_token", "card_last4")},
        card_token=d.card.token,
        card_last4=d.card.last4,
    )


def _report_out(r: ValidationReport) -> ValidationOut:
    return ValidationOut(
        ready=r.ready,
        documentary=r.documentary.__dict__,
        compelling_evidence_3_0={
            "applicable": r.ce3_applicable,
            "satisfied": r.ce3_satisfied,
            "checks": [c.__dict__ for c in r.ce3_checks],
        },
    )


def _transition(dispute: Dispute, to: DisputeStatus, user, note: str | None, db) -> None:
    try:
        event = apply_transition(dispute, to, user, note)
    except InvalidTransition as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except TransitionForbidden as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from None
    db.add(event)


@router.post("", response_model=DisputeOut, status_code=status.HTTP_201_CREATED)
async def create_dispute(body: DisputeCreate, db: DB, user: CurrentUser) -> DisputeOut:
    card = await tokenizer.get_card_by_token(db, user, body.card_token)
    if card is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Card token not found")
    network = Network(card.brand)
    reason = resolve_reason_code(network, body.claim_type)

    dispute = Dispute(
        id=uuid.uuid4(),
        owner_id=card.owner_id,
        card_id=card.id,
        network=network,
        claim_type=body.claim_type,
        reason_code=reason.code,
        reason_title=reason.title,
        transaction_id=body.transaction_id,
        transaction_date=body.transaction_date,
        amount_minor=body.amount_minor,
        currency=body.currency,
        description=body.description,
        transaction_signals=body.transaction_signals.model_dump(),
        prior_transactions=[],
        status=DisputeStatus.OPEN,
        response_due_at=datetime.now(UTC) + timedelta(days=settings.DISPUTE_RESPONSE_DAYS),
    )
    dispute.card = card
    try:
        async with db.begin_nested():
            db.add(dispute)
            db.add(DisputeEvent(dispute_id=dispute.id, from_status=None, to_status=DisputeStatus.OPEN, actor_id=user.id))
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "A dispute already exists for this transaction") from None
    audit(db, user, "dispute.create", "dispute", dispute.id, reason_code=reason.code, network=network.value)
    await db.flush()
    dispute = await load_dispute(db, user, dispute.id)
    return _out(dispute)


@router.get("", response_model=DisputePage)
async def list_disputes(
    db: DB,
    user: CurrentUser,
    status_filter: Annotated[DisputeStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DisputePage:
    where = []
    if user.role != Role.ADMIN:
        where.append(Dispute.owner_id == user.id)
    if status_filter:
        where.append(Dispute.status == status_filter)
    total = (await db.execute(select(func.count()).select_from(Dispute).where(*where))).scalar_one()
    rows = (
        await db.execute(
            select(Dispute).where(*where).order_by(Dispute.created_at.desc(), Dispute.id).limit(limit).offset(offset)
        )
    ).scalars().unique()
    return DisputePage(items=[DisputeSummary.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/{dispute_id}", response_model=DisputeOut)
async def get_dispute(dispute_id: uuid.UUID, db: DB, user: CurrentUser) -> DisputeOut:
    return _out(await load_dispute(db, user, dispute_id))


@router.put("/{dispute_id}/prior-transactions", response_model=DisputeOut)
async def set_prior_transactions(dispute_id: uuid.UUID, body: PriorTransactionsIn, db: DB, user: CurrentUser) -> DisputeOut:
    """Supply historical transactions used for Visa Compelling Evidence 3.0 (replaces any previous list)."""
    dispute = await load_dispute(db, user, dispute_id, lock=True)
    if dispute.status != DisputeStatus.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Dispute is no longer open")
    dispute.prior_transactions = body.model_dump(mode="json")["prior_transactions"]
    audit(db, user, "dispute.prior_transactions", "dispute", dispute.id, count=len(dispute.prior_transactions))
    return _out(dispute)


@router.get("/{dispute_id}/validation", response_model=ValidationOut)
async def validate(dispute_id: uuid.UUID, db: DB, user: CurrentUser) -> ValidationOut:
    """Dry-run the pre-submission checks (documentary + Visa CE 3.0)."""
    return _report_out(validate_defence(await load_dispute(db, user, dispute_id)))


@router.post("/{dispute_id}/evidence", response_model=EvidenceOut, status_code=status.HTTP_201_CREATED)
async def upload_evidence(
    dispute_id: uuid.UUID,
    db: DB,
    user: CurrentUser,
    category: Annotated[EvidenceCategory, Form()],
    file: Annotated[UploadFile, File()],
) -> Evidence:
    dispute = await load_dispute(db, user, dispute_id, lock=True)
    # Read one byte past the limit so oversized uploads are detected without buffering them whole.
    data = await file.read(settings.EVIDENCE_MAX_FILE_BYTES + 1)
    try:
        evidence = await evidence_service.add_evidence(db, dispute, user, category, file.filename or "upload", data)
    except evidence_service.EvidenceError as e:
        raise HTTPException(e.status_code, str(e)) from None
    audit(db, user, "evidence.upload", "evidence", evidence.id, dispute_id=dispute.id, category=category.value)
    return evidence


@router.get("/{dispute_id}/evidence/{evidence_id}/download")
async def download_evidence(dispute_id: uuid.UUID, evidence_id: uuid.UUID, db: DB, user: CurrentUser) -> Response:
    dispute = await load_dispute(db, user, dispute_id)
    evidence = next((e for e in dispute.evidence if e.id == evidence_id), None)
    if evidence is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence not found")
    try:
        data = await evidence_service.read_evidence(evidence)
    except (StorageError, CryptoError):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Evidence could not be retrieved") from None
    audit(db, user, "evidence.download", "evidence", evidence.id, dispute_id=dispute.id)
    return Response(
        content=data,
        media_type=evidence.content_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(evidence.original_filename)}"},
    )


@router.post("/{dispute_id}/submit", response_model=DisputeOut)
async def submit_defence(dispute_id: uuid.UUID, body: NoteIn, db: DB, user: CurrentUser) -> DisputeOut:
    """Open -> Under Review. Runs the pre-submission validation first and refuses if it fails."""
    dispute = await load_dispute(db, user, dispute_id, lock=True)
    if dispute.status != DisputeStatus.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Dispute is already '{dispute.status.value}'")
    if as_utc(dispute.response_due_at) < datetime.now(UTC):
        raise HTTPException(status.HTTP_409_CONFLICT, "The response deadline for this dispute has passed")
    report = validate_defence(dispute)
    if not report.ready:
        raise HTTPException(
            422,
            {"message": "Evidence does not meet submission requirements", "validation": _report_out(report).model_dump()},
        )
    _transition(dispute, DisputeStatus.UNDER_REVIEW, user, body.note, db)
    audit(db, user, "dispute.submit", "dispute", dispute.id)
    await db.flush()
    return _out(await load_dispute(db, user, dispute.id))


@router.post("/{dispute_id}/accept", response_model=DisputeOut)
async def accept_liability(dispute_id: uuid.UUID, body: NoteIn, db: DB, user: CurrentUser) -> DisputeOut:
    """Merchant concedes: Open -> Lost."""
    dispute = await load_dispute(db, user, dispute_id, lock=True)
    if dispute.status != DisputeStatus.OPEN:
        # Wrong state is a conflict regardless of role (Under Review -> Lost is an admin-only decision).
        raise HTTPException(status.HTTP_409_CONFLICT, f"Dispute is already '{dispute.status.value}'")
    _transition(dispute, DisputeStatus.LOST, user, body.note or "Liability accepted by merchant", db)
    audit(db, user, "dispute.accept_liability", "dispute", dispute.id)
    await db.flush()
    return _out(await load_dispute(db, user, dispute.id))


@router.post("/{dispute_id}/resolve", response_model=DisputeOut)
async def resolve(dispute_id: uuid.UUID, body: ResolveIn, db: DB, admin: AdminUser) -> DisputeOut:
    """Record the network's decision: Under Review -> Won | Lost (administrators only)."""
    dispute = await load_dispute(db, admin, dispute_id, lock=True)
    _transition(dispute, body.outcome, admin, body.note, db)
    audit(db, admin, "dispute.resolve", "dispute", dispute.id, outcome=body.outcome.value)
    await db.flush()
    return _out(await load_dispute(db, admin, dispute.id))
