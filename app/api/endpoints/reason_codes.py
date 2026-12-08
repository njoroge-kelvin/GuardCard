import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, AdminUser, CurrentUser
from app.models.enums import DisputeCategory, Network
from app.models.models import EvidenceRequirement, ReasonCode, ReasonCodeMapping
from app.schemas.schemas import (
    EvidenceRequirementOut,
    MappingIn,
    ReasonCodeCreate,
    ReasonCodeOut,
    ReasonCodeUpdate,
    ResolvedReasonCodeOut,
)
from app.services import reason_code_engine
from app.services.audit import audit

router = APIRouter()


@router.get("/reason-codes", response_model=list[ReasonCodeOut], summary="List reason codes")
async def list_codes(
    db: DB,
    _: CurrentUser,
    network: Network | None = None,
    category: str | None = Query(
        None, description="Network category, e.g. 'Fraud' (case-insensitive)"
    ),
    include_inactive: bool = False,
) -> list[ReasonCode]:
    return await reason_code_engine.list_reason_codes(db, network, category, include_inactive)


@router.get(
    "/reason-codes/resolve",
    response_model=ResolvedReasonCodeOut,
    summary="Which code applies to a category?",
)
async def resolve(
    db: DB, _: CurrentUser, network: Network, dispute_category: DisputeCategory
) -> ResolvedReasonCodeOut:
    r = await reason_code_engine.resolve_reason_code(db, network, dispute_category)
    return ResolvedReasonCodeOut(
        reason_code=ReasonCodeOut.model_validate(r.reason_code) if r.reason_code else None,
        needs_manual_review=r.needs_manual_review,
        note=r.note,
        checklist_codes=list(r.checklist_codes),
    )


@router.post(
    "/reason-codes",
    response_model=ReasonCodeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a reason code (admin)",
)
async def create_code(body: ReasonCodeCreate, db: DB, admin: AdminUser) -> ReasonCode:
    rc = ReasonCode(**body.model_dump())
    try:
        async with db.begin_nested():
            db.add(rc)
    except IntegrityError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That reason code already exists for the network"
        ) from None
    audit(
        db,
        admin,
        "reason_code.create",
        "reason_code",
        rc.id,
        network=rc.network.value,
        code=rc.code,
    )
    return rc


@router.patch(
    "/reason-codes/{reason_code_id}",
    response_model=ReasonCodeOut,
    summary="Edit or deactivate a reason code (admin)",
)
async def update_code(
    reason_code_id: str, body: ReasonCodeUpdate, db: DB, admin: AdminUser
) -> ReasonCode:
    try:
        rc = await db.get(ReasonCode, uuid.UUID(reason_code_id))
    except ValueError:
        rc = None
    if rc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reason code not found")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(rc, k, v)
    audit(
        db,
        admin,
        "reason_code.update",
        "reason_code",
        rc.id,
        fields=",".join(sorted(changes)),
    )
    return rc


@router.put(
    "/reason-codes/mappings",
    response_model=ResolvedReasonCodeOut,
    summary="Map a (network, category) to a code (admin)",
)
async def set_mapping(body: MappingIn, db: DB, admin: AdminUser) -> ResolvedReasonCodeOut:
    rc = (
        await db.execute(
            select(ReasonCode).where(
                ReasonCode.network == body.network, ReasonCode.code == body.reason_code
            )
        )
    ).scalar_one_or_none()
    if rc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown reason code for that network")
    mapping = (
        await db.execute(
            select(ReasonCodeMapping).where(
                ReasonCodeMapping.network == body.network,
                ReasonCodeMapping.dispute_category == body.dispute_category,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        db.add(
            ReasonCodeMapping(
                network=body.network,
                dispute_category=body.dispute_category,
                reason_code_id=rc.id,
            )
        )
    else:
        mapping.reason_code_id = rc.id
    audit(
        db,
        admin,
        "reason_code.map",
        "reason_code",
        rc.id,
        network=body.network.value,
        category=body.dispute_category.value,
    )
    await db.flush()
    db.expire_all()
    r = await reason_code_engine.resolve_reason_code(db, body.network, body.dispute_category)
    return ResolvedReasonCodeOut(
        reason_code=ReasonCodeOut.model_validate(r.reason_code) if r.reason_code else None,
        needs_manual_review=r.needs_manual_review,
        note=r.note,
        checklist_codes=list(r.checklist_codes),
    )


@router.get(
    "/evidence-requirements",
    response_model=list[EvidenceRequirementOut],
    summary="List the evidence checklist",
)
async def list_requirements(
    db: DB,
    _: CurrentUser,
    network: Network | None = None,
    reason_code: str | None = None,
) -> list[EvidenceRequirement]:
    q = select(EvidenceRequirement).order_by(EvidenceRequirement.code)
    if network:
        q = q.where(EvidenceRequirement.network == network)
    if reason_code:
        q = q.where(
            (EvidenceRequirement.reason_code.is_(None))
            | (EvidenceRequirement.reason_code == reason_code)
        )
    return list((await db.execute(q)).scalars())
