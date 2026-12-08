import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, AdminUser, CurrentUser, MerchantUser, load_dispute
from app.core.config import settings
from app.models.enums import (
    DisputeCategory,
    DisputeState,
    Network,
    Role,
)
from app.models.models import Dispute, DisputeStateHistory
from app.schemas.schemas import (
    ClassifyIn,
    DisputeCreate,
    DisputeOut,
    DisputePage,
    DisputeSummary,
    StateHistoryOut,
)
from app.services import reason_code_engine, tokenizer_engine
from app.services.audit import audit
from app.services.dispute_classifier import ClaimFacts, get_classifier

router = APIRouter()


def _out(d: Dispute) -> DisputeOut:
    return DisputeOut(
        id=d.id,
        merchant_id=d.merchant_id,
        card_token=d.card_token.token,
        card_last4=d.card_token.last4,
        network=d.network,
        category=d.category,
        reason_code=d.reason_code.code if d.reason_code else None,
        reason_description=d.reason_code.description if d.reason_code else None,
        needs_manual_review=d.needs_manual_review,
        claim=d.claim,
        transaction_id=d.transaction_id,
        transaction_date=d.transaction_date,
        amount_minor=d.amount_minor,
        currency=d.currency,
        description=d.description,
        transaction_signals=d.transaction_signals,
        prior_transactions=d.prior_transactions,
        state=d.state,
        response_due_at=d.response_due_at,
        resolved_at=d.resolved_at,
        created_at=d.created_at,
        updated_at=d.updated_at,
        state_history=[StateHistoryOut.model_validate(h) for h in d.state_history],
    )


@router.post(
    "/disputes",
    response_model=DisputeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Open a dispute",
)
async def create_dispute(body: DisputeCreate, db: DB, user: MerchantUser) -> DisputeOut:
    """The card's network comes from its token. The claim is classified into a dispute category, and the
    category + network resolve to a reason code. Unclassifiable claims are flagged `needs_manual_review`."""
    card = await tokenizer_engine.get_card_by_token(db, user, body.card_token)
    if card is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Card token not found")
    network = Network(card.brand)
    category = get_classifier().classify(
        ClaimFacts(body.claim.cardholder_reason, body.claim.card_present, body.claim.chip_read)
    )
    resolved = await reason_code_engine.resolve_reason_code(db, network, category)

    dispute = Dispute(
        id=uuid.uuid4(),
        merchant_id=card.merchant_id,
        card_token_id=card.id,
        network=network,
        category=category,
        reason_code_id=resolved.reason_code.id if resolved.reason_code else None,
        needs_manual_review=resolved.needs_manual_review,
        claim=body.claim.model_dump(mode="json"),
        transaction_id=body.transaction_id,
        transaction_date=body.transaction_date,
        amount_minor=body.amount_minor,
        currency=body.currency,
        description=body.description,
        transaction_signals=body.transaction_signals.model_dump(),
        prior_transactions=[],
        state=DisputeState.OPEN,
        response_due_at=datetime.now(UTC) + timedelta(days=settings.DISPUTE_RESPONSE_DAYS),
    )
    try:
        async with db.begin_nested():
            db.add(dispute)
            db.add(
                DisputeStateHistory(
                    dispute_id=dispute.id,
                    from_state=None,
                    to_state=DisputeState.OPEN,
                    actor_id=user.id,
                    reason=resolved.note,
                )
            )
    except IntegrityError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A dispute already exists for this transaction"
        ) from None
    audit(
        db,
        user,
        "dispute.create",
        "dispute",
        dispute.id,
        network=network.value,
        reason_code=resolved.reason_code.code if resolved.reason_code else "needs_manual_review",
    )
    return _out(await load_dispute(db, user, dispute.id))


@router.get("/disputes", response_model=DisputePage, summary="List disputes")
async def list_disputes(
    db: DB,
    user: CurrentUser,
    state: DisputeState | None = None,
    network: Network | None = None,
    category: DisputeCategory | None = None,
    merchant_id: Annotated[uuid.UUID | None, Query(description="Admins only")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DisputePage:
    where = []
    if user.role == Role.ADMIN:
        if merchant_id:
            where.append(Dispute.merchant_id == merchant_id)
    else:
        where.append(
            Dispute.merchant_id == user.merchant_id
        )  # tenants only ever see their own merchant
    if state:
        where.append(Dispute.state == state)
    if network:
        where.append(Dispute.network == network)
    if category:
        where.append(Dispute.category == category)
    total = (await db.execute(select(func.count()).select_from(Dispute).where(*where))).scalar_one()
    rows = (
        (
            await db.execute(
                select(Dispute)
                .where(*where)
                .order_by(Dispute.created_at.desc(), Dispute.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .unique()
    )
    return DisputePage(
        items=[DisputeSummary.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/disputes/{dispute_id}",
    response_model=DisputeOut,
    summary="Get a dispute with its state history",
)
async def get_dispute(dispute_id: uuid.UUID, db: DB, user: CurrentUser) -> DisputeOut:
    return _out(await load_dispute(db, user, dispute_id))


@router.post(
    "/disputes/{dispute_id}/classify",
    response_model=DisputeOut,
    summary="Assign a category to a dispute needing manual review (admin)",
)
async def classify_dispute(
    dispute_id: uuid.UUID, body: ClassifyIn, db: DB, admin: AdminUser
) -> DisputeOut:
    dispute = await load_dispute(db, admin, dispute_id, lock=True)
    if dispute.state != DisputeState.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only open disputes can be reclassified")
    resolved = await reason_code_engine.resolve_reason_code(db, dispute.network, body.category)
    if resolved.reason_code is None:
        raise HTTPException(422, resolved.note or "No reason code is mapped for that category")
    dispute.category = body.category
    dispute.reason_code_id = resolved.reason_code.id
    dispute.needs_manual_review = False
    audit(
        db,
        admin,
        "dispute.classify",
        "dispute",
        dispute.id,
        category=body.category.value,
        reason_code=resolved.reason_code.code,
    )
    await db.flush()
    return _out(await load_dispute(db, admin, dispute.id))
