"""Reason-code engine: (network, dispute category) -> ReasonCode, looked up in the database.

The mapping lives in the ``reason_code_mappings`` / ``reason_codes`` tables (seeded by migration), so
compliance can update network codes without a deploy. Combinations that can't be resolved are never
silently defaulted: the result carries ``needs_manual_review=True`` and an explicit reason.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import DisputeCategory, Network
from app.models.models import EvidenceRequirement, ReasonCode, ReasonCodeMapping


@dataclass
class ResolvedReasonCode:
    reason_code: ReasonCode | None
    needs_manual_review: bool
    note: str | None = None
    # Reference to the evidence checklist: the codes of the requirements that apply to this dispute.
    checklist_codes: tuple[str, ...] = ()


async def resolve_reason_code(
    db: AsyncSession, network: Network, category: DisputeCategory | None
) -> ResolvedReasonCode:
    if category is None:
        return ResolvedReasonCode(
            None, True, "Claim could not be classified into a dispute category"
        )
    mapping = (
        await db.execute(
            select(ReasonCodeMapping).where(
                ReasonCodeMapping.network == network,
                ReasonCodeMapping.dispute_category == category,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        return ResolvedReasonCode(
            None,
            True,
            f"No {network.value} reason code is mapped to '{category.value}'",
        )
    if not mapping.reason_code.is_active:
        return ResolvedReasonCode(
            None,
            True,
            f"{network.value} reason code {mapping.reason_code.code} is inactive; remap '{category.value}'",
        )
    resolved = ResolvedReasonCode(mapping.reason_code, False)
    resolved.checklist_codes = await _checklist(db, network, category, mapping.reason_code.code)
    return resolved


async def _checklist(
    db: AsyncSession, network: Network, category: DisputeCategory, reason_code: str
) -> tuple[str, ...]:
    reqs = (
        await db.execute(
            select(EvidenceRequirement.code)
            .where(
                EvidenceRequirement.network == network,
                EvidenceRequirement.is_active.is_(True),
                (EvidenceRequirement.reason_code.is_(None))
                | (EvidenceRequirement.reason_code == reason_code),
                (EvidenceRequirement.dispute_category.is_(None))
                | (EvidenceRequirement.dispute_category == category),
            )
            .order_by(EvidenceRequirement.code)
        )
    ).scalars()
    return tuple(reqs)


async def list_reason_codes(
    db: AsyncSession,
    network: Network | None = None,
    category: str | None = None,
    include_inactive: bool = False,
) -> list[ReasonCode]:
    q = select(ReasonCode).order_by(ReasonCode.network, ReasonCode.code)
    if network:
        q = q.where(ReasonCode.network == network)
    if category:
        q = q.where(ReasonCode.category.ilike(category))
    if not include_inactive:
        q = q.where(ReasonCode.is_active.is_(True))
    return list((await db.execute(q)).scalars())
