import uuid
from datetime import date, timedelta

import pytest

from app.models.enums import ClaimType, DisputeStatus, EvidenceCategory, Network, Role
from app.models.models import Dispute, Evidence, User
from app.services import compelling_evidence as ce
from app.services.reason_codes import REQUIRED_EVIDENCE, list_reason_codes, resolve_reason_code
from app.services.state_machine import InvalidTransition, TransitionForbidden, apply_transition
from app.services.tokenizer import detect_brand, luhn_valid, normalize_pan, TokenizationError


# --- tokenizer helpers -------------------------------------------------------------
@pytest.mark.parametrize("pan", ["4111111111111111", "5555555555554444", "4012888888881881", "2223003122003222"])
def test_luhn_accepts_valid(pan):
    assert luhn_valid(pan)


@pytest.mark.parametrize("pan", ["4111111111111112", "5555555555554445", "1234567812345678"])
def test_luhn_rejects_invalid(pan):
    assert not luhn_valid(pan)


def test_brand_detection():
    assert detect_brand("4111111111111111") == Network.VISA
    assert detect_brand("4222222222222") == Network.VISA  # 13-digit
    assert detect_brand("5555555555554444") == Network.MASTERCARD
    assert detect_brand("2223003122003222") == Network.MASTERCARD  # 2-series
    assert detect_brand("378282246310005") is None  # Amex unsupported
    assert detect_brand("6011111111111117") is None


def test_normalize_pan():
    assert normalize_pan("4111 1111-1111 1111") == "4111111111111111"
    with pytest.raises(TokenizationError):
        normalize_pan("4111abcd")


# --- reason codes --------------------------------------------------------------------
def test_headline_mappings_from_readme():
    v = resolve_reason_code(Network.VISA, ClaimType.UNAUTHORIZED_CARD_ABSENT)
    m = resolve_reason_code(Network.MASTERCARD, ClaimType.UNAUTHORIZED_CARD_ABSENT)
    assert (v.code, v.title) == ("10.4", "Other Fraud - Card-Absent Environment")
    assert (m.code, m.title) == ("4837", "No Cardholder Authorization")


def test_every_claim_type_is_covered_on_both_networks():
    for claim in ClaimType:
        assert claim in REQUIRED_EVIDENCE
        for net in Network:
            assert resolve_reason_code(net, claim).code


def test_visa_codes_look_like_visa_and_mastercard_like_mastercard():
    for rc in list_reason_codes(Network.VISA):
        assert "." in rc.code
    for rc in list_reason_codes(Network.MASTERCARD):
        assert rc.code.isdigit() and len(rc.code) == 4
    assert len({(r.network, r.code) for r in list_reason_codes()}) == len(list_reason_codes())


# --- state machine -------------------------------------------------------------------
def _dispute(status=DisputeStatus.OPEN) -> Dispute:
    return Dispute(id=uuid.uuid4(), status=status)


def _user(role: Role) -> User:
    return User(id=uuid.uuid4(), role=role)


S = DisputeStatus


@pytest.mark.parametrize(
    "frm,to,role",
    [(S.OPEN, S.UNDER_REVIEW, Role.MERCHANT), (S.OPEN, S.LOST, Role.MERCHANT),
     (S.UNDER_REVIEW, S.WON, Role.ADMIN), (S.UNDER_REVIEW, S.LOST, Role.ADMIN)],
)
def test_allowed_transitions(frm, to, role):
    d = _dispute(frm)
    event = apply_transition(d, to, _user(role), "note")
    assert d.status == to and event.from_status == frm and event.to_status == to


@pytest.mark.parametrize(
    "frm,to",
    [(S.OPEN, S.WON), (S.UNDER_REVIEW, S.OPEN), (S.WON, S.LOST), (S.LOST, S.WON),
     (S.WON, S.OPEN), (S.LOST, S.UNDER_REVIEW), (S.OPEN, S.OPEN)],
)
def test_illegal_transitions(frm, to):
    with pytest.raises(InvalidTransition):
        apply_transition(_dispute(frm), to, _user(Role.ADMIN))


def test_merchant_cannot_decide_outcome():
    for to in (S.WON, S.LOST):
        with pytest.raises(TransitionForbidden):
            apply_transition(_dispute(S.UNDER_REVIEW), to, _user(Role.MERCHANT))


def test_terminal_states_set_resolved_at():
    d = _dispute(S.UNDER_REVIEW)
    apply_transition(d, S.WON, _user(Role.ADMIN))
    assert d.resolved_at is not None


# --- Compelling Evidence 3.0 ----------------------------------------------------------
TXN_DATE = date(2026, 6, 1)
SIGNALS = {"ip_address": "203.0.113.7", "device_id": "dev-1", "account_id": "acct-9",
           "shipping_address": "1 Main St", "is_physical_goods": False}


def prior(tid, days_before=200, undisputed=True, **over):
    p = {"transaction_id": tid, "date": (TXN_DATE - timedelta(days=days_before)).isoformat(),
         "ip_address": "203.0.113.7", "device_id": "dev-1", "account_id": None,
         "shipping_address": None, "undisputed": undisputed}
    p.update(over)
    return p


def visa_104(priors, signals=None, evidence=()):
    d = Dispute(id=uuid.uuid4(), network=Network.VISA, reason_code="10.4",
                claim_type=ClaimType.UNAUTHORIZED_CARD_ABSENT, transaction_id="txn_now",
                transaction_date=TXN_DATE, transaction_signals=signals or dict(SIGNALS),
                prior_transactions=priors)
    d.evidence = [Evidence(category=c) for c in evidence]
    return d


def test_ce3_satisfied_with_two_good_priors():
    r = ce.validate_defence(visa_104([prior("a"), prior("b", 150)]))
    assert r.ce3_applicable and r.ce3_satisfied and r.ready
    assert not r.documentary.passed  # ready purely via CE 3.0


def test_ce3_needs_two_priors():
    r = ce.validate_defence(visa_104([prior("a")]))
    assert not r.ce3_satisfied and not r.ready


@pytest.mark.parametrize("days", [119, 366, 0, 30])
def test_ce3_window_is_120_to_365_days(days):
    r = ce.validate_defence(visa_104([prior("a", days), prior("b", days)]))
    assert not r.ce3_satisfied
    assert "days before" in r.ce3_checks[0].detail


@pytest.mark.parametrize("days", [120, 365])
def test_ce3_window_boundaries_inclusive(days):
    assert ce.validate_defence(visa_104([prior("a", days), prior("b", days)])).ce3_satisfied


def test_ce3_ignores_disputed_priors_duplicates_and_self():
    priors = [prior("a", undisputed=False), prior("b"), prior("b"), prior("txn_now")]
    r = ce.validate_defence(visa_104(priors))
    assert not r.ce3_satisfied
    d = r.ce3_checks[0].detail
    assert "not marked undisputed" in d and "duplicate" in d and "disputed transaction itself" in d


def test_ce3_needs_two_matching_elements_including_ip_or_device():
    # only one element matches
    weak = [prior("a", device_id="other"), prior("b", device_id="other")]
    assert not ce.validate_defence(visa_104(weak)).ce3_satisfied
    # two elements match but neither is IP/device (account + address)
    soft = {"account_id": "acct-9", "shipping_address": "1 Main St"}
    p = [prior("a", ip_address=None, device_id=None, account_id="acct-9", shipping_address="1 Main St"),
         prior("b", ip_address=None, device_id=None, account_id="acct-9", shipping_address="1 Main St")]
    r = ce.validate_defence(visa_104(p, signals={**SIGNALS, **soft}))
    assert not r.ce3_satisfied and "IP address or device ID" in r.ce3_checks[0].detail
    # IP + account is fine
    ok = [prior("a", device_id=None, account_id="acct-9"), prior("b", device_id=None, account_id="acct-9")]
    assert ce.validate_defence(visa_104(ok)).ce3_satisfied


def test_ce3_matching_is_case_insensitive_and_ignores_blanks():
    assert ce.matching_elements({"ip_address": " ABC ", "device_id": ""}, {"ip_address": "abc", "device_id": ""}) == ["ip_address"]


def test_ce3_physical_goods_require_shipping_match():
    sig = {**SIGNALS, "is_physical_goods": True}
    no_ship = [prior("a"), prior("b")]
    assert not ce.validate_defence(visa_104(no_ship, signals=sig)).ce3_satisfied
    ship = [prior("a", shipping_address="1 main st"), prior("b", shipping_address="1 MAIN ST")]
    assert ce.validate_defence(visa_104(ship, signals=sig)).ce3_satisfied


def test_ce3_malformed_prior_date_does_not_crash():
    r = ce.validate_defence(visa_104([{"transaction_id": "a", "date": "garbage", "undisputed": True}]))
    assert not r.ce3_satisfied and "invalid date" in r.ce3_checks[0].detail


def test_ce3_not_applicable_to_other_codes_or_mastercard():
    d = visa_104([prior("a"), prior("b")])
    d.reason_code = "13.1"
    assert not ce.validate_defence(d).ce3_applicable
    d = visa_104([prior("a"), prior("b")])
    d.network = Network.MASTERCARD
    d.reason_code = "4837"
    r = ce.validate_defence(d)
    assert not r.ce3_applicable and not r.ready


def test_documentary_evidence_alone_is_enough():
    r = ce.validate_defence(visa_104([], evidence=[EvidenceCategory.AUTHORIZATION_RECORD]))
    assert r.ready and r.documentary.passed and not r.ce3_satisfied


def test_irrelevant_evidence_category_does_not_count():
    r = ce.validate_defence(visa_104([], evidence=[EvidenceCategory.REFUND_RECORD]))
    assert not r.ready
