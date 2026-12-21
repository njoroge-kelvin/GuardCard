import uuid
from datetime import date, timedelta

import pytest

from app.models.enums import DisputeCategory, EvidenceCategory, Network, RequirementKind
from app.models.models import Dispute, Evidence, EvidenceRequirement, ReasonCode
from app.seed.reference_data import EVIDENCE_REQUIREMENTS
from app.services import evidence_validator as ev

TXN_DATE = date(2026, 6, 1)
SIGNALS = {
    "ip_address": "203.0.113.7",
    "device_id": "dev-1",
    "account_id": "acct-9",
    "shipping_address": "1 Main St",
    "is_physical_goods": False,
}


def requirements() -> list[EvidenceRequirement]:
    return [
        EvidenceRequirement(
            **{
                **r,
                "network": Network(r["network"]),
                "kind": RequirementKind(r["kind"]),
                "is_active": True,
                "evidence_category": EvidenceCategory(r["evidence_category"])
                if r["evidence_category"]
                else None,
                "dispute_category": DisputeCategory(r["dispute_category"])
                if r["dispute_category"]
                else None,
            }
        )
        for r in EVIDENCE_REQUIREMENTS
    ]


def prior(tid, days_before=200, undisputed=True, **over):
    p = {
        "transaction_id": tid,
        "date": (TXN_DATE - timedelta(days=days_before)).isoformat(),
        "ip_address": "203.0.113.7",
        "device_id": "dev-1",
        "account_id": None,
        "shipping_address": None,
        "undisputed": undisputed,
    }
    p.update(over)
    return p


def dispute(
    network=Network.VISA,
    code="10.4",
    category=DisputeCategory.FRAUD_NO_AUTH_CARD_ABSENT,
    priors=(),
    evidence=(),
    signals=None,
):
    d = Dispute(
        id=uuid.uuid4(),
        network=network,
        category=category,
        transaction_id="txn_now",
        transaction_date=TXN_DATE,
        transaction_signals=signals or dict(SIGNALS),
        prior_transactions=list(priors),
    )
    d.reason_code = ReasonCode(network=network, code=code, description="x", category="Fraud")
    d.evidence = [Evidence(category=c) for c in evidence]
    return d


def run(d):
    return ev.validate_evidence(d, requirements())


# --- CE 3.0 -------------------------------------------------------------------------------------------
def test_ce3_passes_with_two_good_priors_and_no_documents():
    r = run(dispute(priors=[prior("a"), prior("b", 150)]))
    assert r.passed and r.score >= 100
    assert "VISA_CE3_PRIOR_TXN_MATCH" in [x.code for x in r.satisfied]


def test_ce3_needs_two_priors():
    r = run(dispute(priors=[prior("a")]))
    assert not r.passed and "VISA_CE3_PRIOR_TXN_MATCH" in [x.code for x in r.missing]


@pytest.mark.parametrize("days", [119, 366, 0, 30])
def test_ce3_window_is_120_to_365_days(days):
    r = run(dispute(priors=[prior("a", days), prior("b", days)]))
    assert not r.passed
    assert any("days before" in m.detail for m in r.missing)


@pytest.mark.parametrize("days", [120, 365])
def test_ce3_window_boundaries_inclusive(days):
    assert run(dispute(priors=[prior("a", days), prior("b", days)])).passed


def test_ce3_ignores_disputed_duplicate_and_self_references():
    ok, detail = ev.check_ce3_prior_transactions(
        dispute(
            priors=[
                prior("a", undisputed=False),
                prior("b"),
                prior("b"),
                prior("txn_now"),
            ]
        )
    )
    assert (
        not ok
        and "not marked undisputed" in detail
        and "duplicate" in detail
        and "disputed transaction itself" in detail
    )


def test_ce3_needs_two_matching_elements_including_ip_or_device():
    assert not run(
        dispute(priors=[prior("a", device_id="other"), prior("b", device_id="other")])
    ).passed  # one match only
    soft = {**SIGNALS, "account_id": "acct-9", "shipping_address": "1 Main St"}
    p = [
        prior(
            t,
            ip_address=None,
            device_id=None,
            account_id="acct-9",
            shipping_address="1 Main St",
        )
        for t in "ab"
    ]
    ok, detail = ev.check_ce3_prior_transactions(dispute(priors=p, signals=soft))
    assert not ok and "IP address or device ID" in detail
    assert run(
        dispute(
            priors=[
                prior("a", device_id=None, account_id="acct-9"),
                prior("b", device_id=None, account_id="acct-9"),
            ]
        )
    ).passed


def test_ce3_matching_is_case_insensitive_and_ignores_blanks():
    assert ev.matching_elements(
        {"ip_address": " ABC ", "device_id": ""}, {"ip_address": "abc", "device_id": ""}
    ) == ["ip_address"]


def test_ce3_physical_goods_require_shipping_match():
    sig = {**SIGNALS, "is_physical_goods": True}
    assert not run(dispute(priors=[prior("a"), prior("b")], signals=sig)).passed
    assert run(
        dispute(
            priors=[
                prior("a", shipping_address="1 main st"),
                prior("b", shipping_address="1 MAIN ST"),
            ],
            signals=sig,
        )
    ).passed


def test_ce3_malformed_prior_does_not_crash():
    ok, detail = ev.check_ce3_prior_transactions(
        dispute(priors=[{"transaction_id": "a", "date": "garbage", "undisputed": True}])
    )
    assert not ok and "invalid date" in detail


def test_ce3_only_applies_to_visa_10_4():
    d = dispute(
        code="13.1",
        category=DisputeCategory.PRODUCT_NOT_RECEIVED,
        priors=[prior("a"), prior("b")],
    )
    assert not run(d).passed  # prior history alone doesn't satisfy a 13.1 dispute
    d = dispute(network=Network.MASTERCARD, code="4837", priors=[prior("a"), prior("b")])
    assert not run(d).passed and not any(x.kind == "data_check" for x in run(d).missing)


# --- document requirements & result shape ------------------------------------------------------------------
def test_documentary_evidence_alone_is_enough():
    r = run(dispute(evidence=[EvidenceCategory.AUTHORIZATION_RECORD]))
    assert r.passed and r.score == 1 and not any(x.kind == "data_check" for x in r.satisfied)


def test_irrelevant_evidence_category_does_not_count():
    assert not run(dispute(evidence=[EvidenceCategory.REFUND_RECORD])).passed


def test_zero_evidence_fails_with_a_clear_summary_and_full_missing_list():
    r = run(dispute())
    assert not r.passed and r.score == 0 and r.max_score > 0 and not r.satisfied and r.missing
    assert r.summary == "No evidence has been uploaded."


def test_partial_evidence_reports_satisfied_and_missing():
    r = run(
        dispute(
            code="13.1",
            category=DisputeCategory.PRODUCT_NOT_RECEIVED,
            evidence=[EvidenceCategory.SHIPPING_PROOF],
        )
    )
    assert r.passed
    assert {x.category for x in r.satisfied} == {
        "delivery"
    } and r.missing  # other accepted categories still listed as missing
    assert all(x.detail for x in r.satisfied + r.missing)


def test_no_applicable_checklist_fails_safe():
    r = ev.validate_evidence(dispute(), [])  # e.g. a dispute awaiting manual classification
    assert not r.passed and "No evidence checklist" in r.summary


def test_every_network_category_pair_has_a_document_checklist():
    reqs = requirements()
    for net in Network:
        for cat in DisputeCategory:
            assert any(
                r.network == net
                and r.dispute_category == cat
                and r.kind == RequirementKind.DOCUMENT
                for r in reqs
            ), (net, cat)


def test_inactive_requirements_are_ignored():
    reqs = requirements()
    for r in reqs:
        r.is_active = False
    assert not ev.validate_evidence(
        dispute(evidence=[EvidenceCategory.AUTHORIZATION_RECORD]), reqs
    ).passed
