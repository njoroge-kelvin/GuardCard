"""Pre-submission evidence validation against the network checklist (``evidence_requirements`` table).

Each applicable requirement is either
  * a ``document`` requirement, satisfied by an uploaded file of ``evidence_category``, or
  * a ``data_check`` requirement, satisfied by a programmatic check over structured data. The only
    built-in one is Visa Compelling Evidence 3.0 (``ce3_prior_transactions``), applicable to reason 10.4.

A dispute may be submitted when EITHER a data check passes (e.g. CE 3.0 proves prior undisputed use of
the card) OR the satisfied document requirements reach ``MIN_DOCUMENT_SCORE``.

The CE 3.0 thresholds below encode the published criteria as best known; verify them against the
current Visa documentation (legal/compliance sign-off required before production):
  * >= 2 prior transactions, undisputed, 120-365 days before the disputed one
  * each matches the disputed transaction on >= 2 of: IP address, device ID, account/login ID, shipping address
  * at least one matched element is IP address or device ID
  * for physical goods, the shipping address must also match
Mastercard has no formally named "CE 3.0"; Mastercard disputes are validated through document requirements.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import RequirementKind
from app.models.models import Dispute, EvidenceRequirement

MIN_DOCUMENT_SCORE = 1
MIN_PRIOR_TRANSACTIONS = 2
MIN_DAYS_BEFORE = 120
MAX_DAYS_BEFORE = 365
MIN_MATCHING_ELEMENTS = 2
STRONG_ELEMENTS = ("ip_address", "device_id")
ALL_ELEMENTS = ("ip_address", "device_id", "account_id", "shipping_address")


@dataclass
class RequirementResult:
    code: str
    description: str
    category: str
    kind: str
    weight: int
    satisfied: bool
    detail: str = ""


@dataclass
class ValidationResult:
    passed: bool
    score: int
    max_score: int
    satisfied: list[RequirementResult] = field(default_factory=list)
    missing: list[RequirementResult] = field(default_factory=list)
    summary: str = ""


# --- CE 3.0 data check ----------------------------------------------------------------------
def _norm(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    return text or None


def matching_elements(disputed: dict, prior: dict) -> list[str]:
    out = []
    for el in ALL_ELEMENTS:
        a, b = _norm(disputed.get(el)), _norm(prior.get(el))
        if a is not None and a == b:
            out.append(el)
    return out


def check_ce3_prior_transactions(dispute: Dispute) -> tuple[bool, str]:
    signals = dispute.transaction_signals or {}
    physical = bool(signals.get("is_physical_goods"))
    qualifying: list[str] = []
    problems: list[str] = []
    seen_ids: set[str] = set()

    for pt in dispute.prior_transactions or []:
        tid = str(pt.get("transaction_id"))
        if tid in seen_ids:
            problems.append(f"{tid}: duplicate entry")
            continue
        seen_ids.add(tid)
        if tid == dispute.transaction_id:
            problems.append(f"{tid}: is the disputed transaction itself")
            continue
        if not pt.get("undisputed", False):
            problems.append(f"{tid}: not marked undisputed")
            continue
        try:
            days = (dispute.transaction_date - date.fromisoformat(pt["date"])).days
        except (KeyError, ValueError, TypeError):
            problems.append(f"{tid}: missing or invalid date")
            continue
        if not MIN_DAYS_BEFORE <= days <= MAX_DAYS_BEFORE:
            problems.append(
                f"{tid}: {days} days before the disputed transaction (need {MIN_DAYS_BEFORE}-{MAX_DAYS_BEFORE})"
            )
            continue
        matched = matching_elements(signals, pt)
        if len(matched) < MIN_MATCHING_ELEMENTS:
            problems.append(
                f"{tid}: only {len(matched)} matching data element(s), need {MIN_MATCHING_ELEMENTS}"
            )
            continue
        if not set(matched) & set(STRONG_ELEMENTS):
            problems.append(f"{tid}: matches must include IP address or device ID")
            continue
        if physical and "shipping_address" not in matched:
            problems.append(f"{tid}: shipping address must match for physical goods")
            continue
        qualifying.append(tid)

    ok = len(qualifying) >= MIN_PRIOR_TRANSACTIONS
    detail = f"{len(qualifying)} qualifying prior transaction(s), need {MIN_PRIOR_TRANSACTIONS}"
    if problems:
        detail += f". Issues: {'; '.join(problems)}"
    return ok, detail


DATA_CHECKS: dict[str, Callable[[Dispute], tuple[bool, str]]] = {
    "ce3_prior_transactions": check_ce3_prior_transactions,
}


# --- requirement loading + scoring ---------------------------------------------------------
def applies_to(req: EvidenceRequirement, dispute: Dispute) -> bool:
    return (
        req.is_active
        and req.network == dispute.network
        and (
            req.reason_code is None
            or (dispute.reason_code is not None and req.reason_code == dispute.reason_code.code)
        )
        and (req.dispute_category is None or req.dispute_category == dispute.category)
    )


async def load_requirements(db: AsyncSession, dispute: Dispute) -> list[EvidenceRequirement]:
    rows = (
        await db.execute(
            select(EvidenceRequirement)
            .where(
                EvidenceRequirement.network == dispute.network,
                EvidenceRequirement.is_active.is_(True),
            )
            .order_by(EvidenceRequirement.code)
        )
    ).scalars()
    return [r for r in rows if applies_to(r, dispute)]


def validate_evidence(
    dispute: Dispute, requirements: list[EvidenceRequirement]
) -> ValidationResult:
    """Pure function: score the dispute's accumulated evidence against the applicable requirements."""
    applicable = [r for r in requirements if applies_to(r, dispute)]
    uploaded = {e.category for e in dispute.evidence}

    results: list[RequirementResult] = []
    for req in applicable:
        if req.kind == RequirementKind.DATA_CHECK:
            check = DATA_CHECKS.get(req.check_name or "")
            ok, detail = check(dispute) if check else (False, f"unknown check '{req.check_name}'")
        else:
            ok = req.evidence_category in uploaded
            detail = (
                "file uploaded"
                if ok
                else f"upload a '{req.evidence_category.value if req.evidence_category else '?'}' file"
            )
        results.append(
            RequirementResult(
                req.code,
                req.description,
                req.category,
                req.kind.value,
                req.weight,
                ok,
                detail,
            )
        )

    satisfied = [r for r in results if r.satisfied]
    missing = [r for r in results if not r.satisfied]
    doc_score = sum(r.weight for r in satisfied if r.kind == RequirementKind.DOCUMENT.value)
    data_ok = any(r.kind == RequirementKind.DATA_CHECK.value for r in satisfied)
    passed = bool(results) and (data_ok or doc_score >= MIN_DOCUMENT_SCORE)

    if not results:
        summary = (
            "No evidence checklist applies to this dispute (it may need manual classification)."
        )
    elif passed:
        summary = "Evidence meets submission requirements."
    elif not uploaded and not dispute.prior_transactions:
        summary = "No evidence has been uploaded."
    else:
        summary = "Evidence does not yet meet submission requirements."
    return ValidationResult(
        passed,
        sum(r.weight for r in satisfied),
        sum(r.weight for r in results),
        satisfied,
        missing,
        summary,
    )
