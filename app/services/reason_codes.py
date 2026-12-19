"""Reason-code rules engine: claim type + card network -> official network reason code.

The tables below are plain data so compliance staff can review and update them
without touching logic. NOTE: they reflect the public Visa (VCR) and Mastercard
Chargeback Guide taxonomies as best known at time of writing. Networks revise
these rulebooks regularly -- have them verified against the current network
documentation before relying on them in production.
"""

from dataclasses import dataclass

from app.models.enums import ClaimType, EvidenceCategory, Network


@dataclass(frozen=True)
class ReasonCode:
    network: Network
    code: str
    title: str
    category: str


# Evidence categories that support a merchant defence for each claim type. At least
# one is required for submission; Visa 10.4 additionally gets Compelling Evidence 3.0.
_E = EvidenceCategory
REQUIRED_EVIDENCE: dict[ClaimType, tuple[frozenset[EvidenceCategory], str]] = {
    ClaimType.UNAUTHORIZED_CARD_ABSENT: (
        frozenset({_E.AUTHORIZATION_RECORD, _E.PRIOR_TRANSACTION_HISTORY, _E.DIGITAL_ACCESS_LOG, _E.SHIPPING_PROOF}),
        "proof the cardholder authorised or benefited (AVS/CVV/3DS result, delivery, usage log, or prior undisputed transactions)",
    ),
    ClaimType.UNAUTHORIZED_CARD_PRESENT: (
        frozenset({_E.RECEIPT, _E.AUTHORIZATION_RECORD}),
        "signed receipt or chip/PIN authorisation record",
    ),
    ClaimType.COUNTERFEIT_EMV_LIABILITY_SHIFT: (
        frozenset({_E.AUTHORIZATION_RECORD, _E.RECEIPT}),
        "proof the transaction was EMV chip-read, or that the issuer/cardholder bears liability",
    ),
    ClaimType.CARDHOLDER_NOT_RECOGNIZED: (
        frozenset({_E.RECEIPT, _E.INVOICE, _E.CUSTOMER_COMMUNICATION, _E.AUTHORIZATION_RECORD}),
        "receipt/invoice or communication that shows the cardholder made the purchase",
    ),
    ClaimType.GOODS_NOT_RECEIVED: (
        frozenset({_E.SHIPPING_PROOF, _E.DELIVERY_SIGNATURE, _E.DIGITAL_ACCESS_LOG}),
        "proof of delivery or digital fulfilment",
    ),
    ClaimType.NOT_AS_DESCRIBED_OR_DEFECTIVE: (
        frozenset({_E.TERMS_AND_POLICIES, _E.CUSTOMER_COMMUNICATION, _E.INVOICE}),
        "product description, return policy, or correspondence showing the item matched what was sold",
    ),
    ClaimType.CANCELLED_RECURRING: (
        frozenset({_E.TERMS_AND_POLICIES, _E.DIGITAL_ACCESS_LOG, _E.CUSTOMER_COMMUNICATION}),
        "cancellation policy, proof no cancellation was received, or usage after the claimed cancellation date",
    ),
    ClaimType.CREDIT_NOT_PROCESSED: (
        frozenset({_E.REFUND_RECORD, _E.TERMS_AND_POLICIES}),
        "refund record, or the refund/return policy that was disclosed",
    ),
    ClaimType.DUPLICATE_PROCESSING: (
        frozenset({_E.RECEIPT, _E.INVOICE}),
        "receipts showing the two transactions were for separate purchases",
    ),
    ClaimType.INCORRECT_AMOUNT: (
        frozenset({_E.RECEIPT, _E.INVOICE}),
        "receipt or invoice showing the charged amount",
    ),
    ClaimType.LATE_PRESENTMENT: (
        frozenset({_E.AUTHORIZATION_RECORD, _E.RECEIPT}),
        "authorisation and transaction dates showing presentment was timely",
    ),
    ClaimType.NO_AUTHORIZATION: (
        frozenset({_E.AUTHORIZATION_RECORD}),
        "authorisation log showing an approval code for this transaction",
    ),
}

# (claim_type) -> (Visa code, Mastercard code)
_VISA: dict[ClaimType, tuple[str, str, str]] = {
    ClaimType.UNAUTHORIZED_CARD_ABSENT: ("10.4", "Other Fraud - Card-Absent Environment", "Fraud"),
    ClaimType.UNAUTHORIZED_CARD_PRESENT: ("10.3", "Other Fraud - Card-Present Environment", "Fraud"),
    ClaimType.COUNTERFEIT_EMV_LIABILITY_SHIFT: ("10.1", "EMV Liability Shift Counterfeit Fraud", "Fraud"),
    ClaimType.CARDHOLDER_NOT_RECOGNIZED: ("10.4", "Other Fraud - Card-Absent Environment", "Fraud"),
    ClaimType.GOODS_NOT_RECEIVED: ("13.1", "Merchandise/Services Not Received", "Consumer Disputes"),
    ClaimType.NOT_AS_DESCRIBED_OR_DEFECTIVE: ("13.3", "Not as Described or Defective Merchandise/Services", "Consumer Disputes"),
    ClaimType.CANCELLED_RECURRING: ("13.2", "Cancelled Recurring Transaction", "Consumer Disputes"),
    ClaimType.CREDIT_NOT_PROCESSED: ("13.6", "Credit Not Processed", "Consumer Disputes"),
    ClaimType.DUPLICATE_PROCESSING: ("12.6.1", "Duplicate Processing", "Processing Errors"),
    ClaimType.INCORRECT_AMOUNT: ("12.5", "Incorrect Amount", "Processing Errors"),
    ClaimType.LATE_PRESENTMENT: ("12.1", "Late Presentment", "Processing Errors"),
    ClaimType.NO_AUTHORIZATION: ("11.3", "No Authorization", "Authorization"),
}

_MASTERCARD: dict[ClaimType, tuple[str, str, str]] = {
    ClaimType.UNAUTHORIZED_CARD_ABSENT: ("4837", "No Cardholder Authorization", "Fraud"),
    ClaimType.UNAUTHORIZED_CARD_PRESENT: ("4837", "No Cardholder Authorization", "Fraud"),
    ClaimType.COUNTERFEIT_EMV_LIABILITY_SHIFT: ("4870", "Chip Liability Shift", "Fraud"),
    ClaimType.CARDHOLDER_NOT_RECOGNIZED: ("4863", "Cardholder Does Not Recognize - Potential Fraud", "Fraud"),
    ClaimType.GOODS_NOT_RECEIVED: ("4855", "Goods or Services Not Provided", "Cardholder Disputes"),
    ClaimType.NOT_AS_DESCRIBED_OR_DEFECTIVE: ("4853", "Cardholder Dispute", "Cardholder Disputes"),
    ClaimType.CANCELLED_RECURRING: ("4841", "Canceled Recurring or Digital Goods Transactions", "Cardholder Disputes"),
    ClaimType.CREDIT_NOT_PROCESSED: ("4860", "Credit Not Processed", "Cardholder Disputes"),
    ClaimType.DUPLICATE_PROCESSING: ("4834", "Point-of-Interaction Error", "Point-of-Interaction Errors"),
    ClaimType.INCORRECT_AMOUNT: ("4831", "Transaction Amount Differs", "Point-of-Interaction Errors"),
    ClaimType.LATE_PRESENTMENT: ("4842", "Late Presentment", "Point-of-Interaction Errors"),
    ClaimType.NO_AUTHORIZATION: ("4808", "Authorization-Related Chargeback", "Authorization"),
}

_TABLES = {Network.VISA: _VISA, Network.MASTERCARD: _MASTERCARD}


def resolve_reason_code(network: Network, claim_type: ClaimType) -> ReasonCode:
    code, title, category = _TABLES[network][claim_type]
    return ReasonCode(network, code, title, category)


def list_reason_codes(network: Network | None = None) -> list[ReasonCode]:
    seen: dict[tuple[Network, str], ReasonCode] = {}
    for net in _TABLES:
        if network and net != network:
            continue
        for claim in ClaimType:
            rc = resolve_reason_code(net, claim)
            seen.setdefault((net, rc.code), rc)
    return sorted(seen.values(), key=lambda r: (r.network.value, r.code))


def required_evidence(claim_type: ClaimType) -> tuple[frozenset[EvidenceCategory], str]:
    return REQUIRED_EVIDENCE[claim_type]
