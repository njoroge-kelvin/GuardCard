import pytest

from app.models.enums import CardholderReason as R
from app.models.enums import DisputeCategory as C
from app.services.dispute_classifier import (
    ClaimFacts,
    RuleBasedClassifier,
    get_classifier,
    set_classifier,
)

clf = RuleBasedClassifier()


@pytest.mark.parametrize(
    "facts,expected",
    [
        (ClaimFacts(R.DID_NOT_AUTHORIZE), C.FRAUD_NO_AUTH_CARD_ABSENT),
        (
            ClaimFacts(R.DID_NOT_AUTHORIZE, card_present=False),
            C.FRAUD_NO_AUTH_CARD_ABSENT,
        ),
        (
            ClaimFacts(R.DID_NOT_AUTHORIZE, card_present=True),
            C.FRAUD_NO_AUTH_CARD_PRESENT,
        ),
        (
            ClaimFacts(R.DID_NOT_AUTHORIZE, card_present=True, chip_read=True),
            C.FRAUD_NO_AUTH_CARD_PRESENT,
        ),
        (
            ClaimFacts(R.DID_NOT_AUTHORIZE, card_present=True, chip_read=False),
            C.FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT,
        ),
        (ClaimFacts(R.DO_NOT_RECOGNIZE), C.FRAUD_NOT_RECOGNIZED),
        (ClaimFacts(R.DID_NOT_RECEIVE), C.PRODUCT_NOT_RECEIVED),
        (ClaimFacts(R.NOT_AS_DESCRIBED), C.PRODUCT_NOT_AS_DESCRIBED),
        (ClaimFacts(R.CANCELLED_SUBSCRIPTION), C.SUBSCRIPTION_CANCELLED),
        (ClaimFacts(R.REFUND_NOT_RECEIVED), C.CREDIT_NOT_PROCESSED),
        (ClaimFacts(R.CHARGED_TWICE), C.DUPLICATE_PROCESSING),
        (ClaimFacts(R.WRONG_AMOUNT), C.INCORRECT_AMOUNT),
        (ClaimFacts(R.CHARGED_TOO_LATE), C.LATE_PRESENTMENT),
        (ClaimFacts(R.NO_AUTHORIZATION_CODE), C.NO_AUTHORIZATION),
    ],
)
def test_rule_based_classification(facts, expected):
    assert clf.classify(facts) == expected


def test_unclassifiable_claims_return_none_never_a_default():
    assert clf.classify(ClaimFacts(R.OTHER)) is None


def test_every_non_other_reason_is_classified():
    for reason in R:
        assert (clf.classify(ClaimFacts(reason)) is None) == (reason == R.OTHER)


def test_every_category_is_reachable():
    reachable = {
        clf.classify(f)
        for f in [
            ClaimFacts(r, cp, chip) for r in R for cp in (None, True) for chip in (None, False)
        ]
    }
    assert set(C) <= reachable


def test_classifier_is_pluggable():
    class AlwaysLate:
        def classify(self, claim):
            return C.LATE_PRESENTMENT

    original = get_classifier()
    try:
        set_classifier(AlwaysLate())
        assert get_classifier().classify(ClaimFacts(R.OTHER)) == C.LATE_PRESENTMENT
    finally:
        set_classifier(original)


async def test_dispute_creation_uses_the_pluggable_classifier(client, merchant_h):
    from tests.conftest import open_dispute

    class AlwaysLate:
        def classify(self, claim):
            return C.LATE_PRESENTMENT

    original = get_classifier()
    try:
        set_classifier(AlwaysLate())
        d = await open_dispute(client, merchant_h)
    finally:
        set_classifier(original)
    assert d["category"] == "late_presentment" and d["reason_code"] == "12.1"
