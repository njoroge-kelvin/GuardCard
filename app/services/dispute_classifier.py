"""Dispute category classification.

Maps the merchant-submitted claim fields to a network-agnostic ``DisputeCategory``. Callers depend only
on the ``DisputeClassifier`` protocol, so an ML-based classifier can replace or wrap the rule-based one
via ``set_classifier()`` without touching any call site.
"""

from dataclasses import dataclass
from typing import Protocol

from app.models.enums import CardholderReason as R
from app.models.enums import DisputeCategory as C


@dataclass(frozen=True)
class ClaimFacts:
    cardholder_reason: R
    card_present: bool | None = None
    chip_read: bool | None = None


class DisputeClassifier(Protocol):
    def classify(self, claim: ClaimFacts) -> C | None:
        """Return the category, or None when the claim cannot be classified (-> manual review)."""
        ...


_SIMPLE_RULES: dict[R, C] = {
    R.DO_NOT_RECOGNIZE: C.FRAUD_NOT_RECOGNIZED,
    R.DID_NOT_RECEIVE: C.PRODUCT_NOT_RECEIVED,
    R.NOT_AS_DESCRIBED: C.PRODUCT_NOT_AS_DESCRIBED,
    R.CANCELLED_SUBSCRIPTION: C.SUBSCRIPTION_CANCELLED,
    R.REFUND_NOT_RECEIVED: C.CREDIT_NOT_PROCESSED,
    R.CHARGED_TWICE: C.DUPLICATE_PROCESSING,
    R.WRONG_AMOUNT: C.INCORRECT_AMOUNT,
    R.CHARGED_TOO_LATE: C.LATE_PRESENTMENT,
    R.NO_AUTHORIZATION_CODE: C.NO_AUTHORIZATION,
}


class RuleBasedClassifier:
    def classify(self, claim: ClaimFacts) -> C | None:
        if claim.cardholder_reason == R.DID_NOT_AUTHORIZE:
            if claim.card_present:
                # Card-present fraud on a transaction that was NOT chip-read falls under the EMV liability shift.
                if claim.chip_read is False:
                    return C.FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT
                return C.FRAUD_NO_AUTH_CARD_PRESENT
            return (
                C.FRAUD_NO_AUTH_CARD_ABSENT
            )  # card-absent (or unknown, the common e-commerce case)
        return _SIMPLE_RULES.get(claim.cardholder_reason)  # OTHER / unknown -> None


_classifier: DisputeClassifier = RuleBasedClassifier()


def get_classifier() -> DisputeClassifier:
    return _classifier


def set_classifier(classifier: DisputeClassifier) -> None:
    global _classifier
    _classifier = classifier
