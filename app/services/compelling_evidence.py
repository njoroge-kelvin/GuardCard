"""Pre-submission validation of a merchant's defence.

Two layers:

1. Documentary check -- at least one uploaded file in a category that supports the
   claim type (see reason_codes.REQUIRED_EVIDENCE). Applies to every dispute.
2. Visa Compelling Evidence 3.0 -- for Visa reason 10.4 (Other Fraud, Card-Absent)
   a merchant can instead prove prior undisputed use of the same card by showing
   >= 2 historical transactions that share enough identifying data with the
   disputed one. Satisfying CE 3.0 on its own makes a 10.4 dispute submittable.

Mastercard has no formally named "CE 3.0"; Mastercard disputes get the documentary
check only.

The thresholds are constants below so they are trivial to adjust. They encode the
published CE 3.0 criteria as best known (verify against the current Visa rules):
  * >= 2 prior transactions, undisputed, 120-365 days before the disputed one
  * each matches the disputed transaction on >= 2 of: IP address, device ID,
    account/login ID, shipping address
  * at least one matched element is IP address or device ID
  * for physical goods, the shipping address must also match
"""

from dataclasses import dataclass, field
from datetime import date

from app.models.enums import Network
from app.models.models import Dispute
from app.services.reason_codes import required_evidence

CE3_REASON_CODE = "10.4"
MIN_PRIOR_TRANSACTIONS = 2
MIN_DAYS_BEFORE = 120
MAX_DAYS_BEFORE = 365
MIN_MATCHING_ELEMENTS = 2
STRONG_ELEMENTS = ("ip_address", "device_id")
ALL_ELEMENTS = ("ip_address", "device_id", "account_id", "shipping_address")


@dataclass
class Check:
    rule: str
    passed: bool
    detail: str


@dataclass
class ValidationReport:
    ready: bool
    documentary: Check
    ce3_applicable: bool
    ce3_satisfied: bool
    ce3_checks: list[Check] = field(default_factory=list)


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


def _check_ce3(dispute: Dispute) -> tuple[bool, list[Check]]:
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
            problems.append(f"{tid}: {days} days before the disputed transaction (need {MIN_DAYS_BEFORE}-{MAX_DAYS_BEFORE})")
            continue
        matched = matching_elements(signals, pt)
        if len(matched) < MIN_MATCHING_ELEMENTS:
            problems.append(f"{tid}: only {len(matched)} matching data element(s), need {MIN_MATCHING_ELEMENTS}")
            continue
        if not set(matched) & set(STRONG_ELEMENTS):
            problems.append(f"{tid}: matches must include IP address or device ID")
            continue
        if physical and "shipping_address" not in matched:
            problems.append(f"{tid}: shipping address must match for physical goods")
            continue
        qualifying.append(tid)

    count_ok = len(qualifying) >= MIN_PRIOR_TRANSACTIONS
    checks = [
        Check(
            "prior_transactions",
            count_ok,
            f"{len(qualifying)} qualifying prior transaction(s), need {MIN_PRIOR_TRANSACTIONS}"
            + (f". Issues: {'; '.join(problems)}" if problems else ""),
        )
    ]
    return count_ok, checks


def validate_defence(dispute: Dispute) -> ValidationReport:
    categories = {e.category for e in dispute.evidence}
    accepted, description = required_evidence(dispute.claim_type)
    have = sorted(c.value for c in categories & accepted)
    documentary = Check(
        "documentary_evidence",
        bool(have),
        f"Found: {', '.join(have)}" if have else f"Upload at least one file of: {', '.join(sorted(c.value for c in accepted))} ({description})",
    )

    ce3_applicable = dispute.network == Network.VISA and dispute.reason_code == CE3_REASON_CODE
    ce3_satisfied, ce3_checks = (False, [])
    if ce3_applicable:
        ce3_satisfied, ce3_checks = _check_ce3(dispute)

    return ValidationReport(
        ready=documentary.passed or ce3_satisfied,
        documentary=documentary,
        ce3_applicable=ce3_applicable,
        ce3_satisfied=ce3_satisfied,
        ce3_checks=ce3_checks,
    )

