"""Reference data: reason codes, (network, category) mappings, evidence requirements.

Single source of truth for BOTH the seed migration (generated from this module, see
scripts/generate_seed_migration.py) and the test fixtures.

IMPORTANT: encoded from public Visa (VCR) / Mastercard Chargeback Guide taxonomies as best known.
Networks revise their rules regularly and Compelling Evidence 3.0 thresholds live in
app/services/evidence_validator.py. Compliance/legal must verify every row against the current
licensed network documentation before production use.
"""

from app.models.enums import DisputeCategory as C
from app.models.enums import EvidenceCategory as E
from app.models.enums import Network as N
from app.models.enums import RequirementKind

# (network, code, description, category, required_evidence_hint)
REASON_CODES: list[tuple[str, str, str, str, str]] = [
    # --- Visa ---
    (
        "visa",
        "10.1",
        "EMV Liability Shift Counterfeit Fraud",
        "Fraud",
        "Proof the transaction was chip-read / EMV compliant.",
    ),
    (
        "visa",
        "10.2",
        "EMV Liability Shift Non-Counterfeit Fraud",
        "Fraud",
        "Proof of chip-and-PIN verification.",
    ),
    (
        "visa",
        "10.3",
        "Other Fraud - Card-Present Environment",
        "Fraud",
        "Signed receipt or chip/PIN authorisation record.",
    ),
    (
        "visa",
        "10.4",
        "Other Fraud - Card-Absent Environment",
        "Fraud",
        "AVS/CVV/3-D Secure result, delivery proof, or Compelling Evidence 3.0 prior-transaction history.",
    ),
    (
        "visa",
        "10.5",
        "Visa Fraud Monitoring Program",
        "Fraud",
        "Generally not defendable; confirm programme status with the acquirer.",
    ),
    (
        "visa",
        "11.1",
        "Card Recurring Transaction",
        "Authorization",
        "Authorisation records for the recurring series.",
    ),
    (
        "visa",
        "11.2",
        "Declined Authorization",
        "Authorization",
        "Approval code showing the transaction was authorised.",
    ),
    (
        "visa",
        "11.3",
        "No Authorization",
        "Authorization",
        "Authorisation log with approval code for this transaction.",
    ),
    (
        "visa",
        "12.1",
        "Late Presentment",
        "Processing Errors",
        "Authorisation and transaction dates showing timely presentment.",
    ),
    (
        "visa",
        "12.2",
        "Incorrect Transaction Code",
        "Processing Errors",
        "Transaction records showing the correct code.",
    ),
    (
        "visa",
        "12.3",
        "Incorrect Currency",
        "Processing Errors",
        "Receipt showing the agreed currency.",
    ),
    (
        "visa",
        "12.4",
        "Incorrect Account Number",
        "Processing Errors",
        "Authorisation showing the account number used.",
    ),
    (
        "visa",
        "12.5",
        "Incorrect Amount",
        "Processing Errors",
        "Receipt or invoice showing the charged amount.",
    ),
    (
        "visa",
        "12.6.1",
        "Duplicate Processing",
        "Processing Errors",
        "Receipts showing two separate purchases.",
    ),
    (
        "visa",
        "12.6.2",
        "Paid by Other Means",
        "Processing Errors",
        "Proof that no other payment was made.",
    ),
    ("visa", "12.7", "Invalid Data", "Processing Errors", "Correct transaction data."),
    (
        "visa",
        "13.1",
        "Merchandise/Services Not Received",
        "Consumer Disputes",
        "Proof of delivery or digital fulfilment.",
    ),
    (
        "visa",
        "13.2",
        "Cancelled Recurring Transaction",
        "Consumer Disputes",
        "Cancellation policy and proof no cancellation was received.",
    ),
    (
        "visa",
        "13.3",
        "Not as Described or Defective Merchandise/Services",
        "Consumer Disputes",
        "Product description, return policy, correspondence.",
    ),
    (
        "visa",
        "13.4",
        "Counterfeit Merchandise",
        "Consumer Disputes",
        "Proof the merchandise was genuine.",
    ),
    (
        "visa",
        "13.5",
        "Misrepresentation",
        "Consumer Disputes",
        "Terms shown to the cardholder at purchase.",
    ),
    (
        "visa",
        "13.6",
        "Credit Not Processed",
        "Consumer Disputes",
        "Refund record, or the disclosed refund policy.",
    ),
    (
        "visa",
        "13.7",
        "Cancelled Merchandise/Services",
        "Consumer Disputes",
        "Cancellation policy and order status.",
    ),
    (
        "visa",
        "13.8",
        "Original Credit Transaction Not Accepted",
        "Consumer Disputes",
        "Records of the credit transaction.",
    ),
    (
        "visa",
        "13.9",
        "Non-Receipt of Cash or Load Transaction Value",
        "Consumer Disputes",
        "Records of the cash/load transaction.",
    ),
    # --- Mastercard ---
    (
        "mastercard",
        "4807",
        "Warning Bulletin File",
        "Authorization",
        "Authorisation records.",
    ),
    (
        "mastercard",
        "4808",
        "Authorization-Related Chargeback",
        "Authorization",
        "Authorisation log with approval code.",
    ),
    (
        "mastercard",
        "4812",
        "Account Number Not On File",
        "Authorization",
        "Authorisation showing the account number.",
    ),
    (
        "mastercard",
        "4831",
        "Transaction Amount Differs",
        "Point-of-Interaction Errors",
        "Receipt or invoice showing the charged amount.",
    ),
    (
        "mastercard",
        "4834",
        "Point-of-Interaction Error",
        "Point-of-Interaction Errors",
        "Receipts showing separate purchases.",
    ),
    (
        "mastercard",
        "4837",
        "No Cardholder Authorization",
        "Fraud",
        "Signed receipt, chip/PIN or 3-D Secure record, AVS/CVC results, proof of delivery.",
    ),
    (
        "mastercard",
        "4840",
        "Fraudulent Processing of Transactions",
        "Fraud",
        "Records showing a single, authorised transaction.",
    ),
    (
        "mastercard",
        "4841",
        "Canceled Recurring or Digital Goods Transactions",
        "Cardholder Disputes",
        "Cancellation policy and usage records.",
    ),
    (
        "mastercard",
        "4842",
        "Late Presentment",
        "Point-of-Interaction Errors",
        "Dates showing timely presentment.",
    ),
    (
        "mastercard",
        "4849",
        "Questionable Merchant Activity",
        "Fraud",
        "Programme status records.",
    ),
    (
        "mastercard",
        "4853",
        "Cardholder Dispute",
        "Cardholder Disputes",
        "Product description, return policy, correspondence.",
    ),
    (
        "mastercard",
        "4855",
        "Goods or Services Not Provided",
        "Cardholder Disputes",
        "Proof of delivery or digital fulfilment.",
    ),
    (
        "mastercard",
        "4859",
        "Addendum, No-show, or ATM Dispute",
        "Cardholder Disputes",
        "Folio/booking terms or ATM records.",
    ),
    (
        "mastercard",
        "4860",
        "Credit Not Processed",
        "Cardholder Disputes",
        "Refund record or disclosed refund policy.",
    ),
    (
        "mastercard",
        "4863",
        "Cardholder Does Not Recognize - Potential Fraud",
        "Fraud",
        "Receipt/invoice or communication showing the cardholder made the purchase.",
    ),
    (
        "mastercard",
        "4870",
        "Chip Liability Shift",
        "Fraud",
        "Proof the transaction was chip-read.",
    ),
    (
        "mastercard",
        "4871",
        "Chip/PIN Liability Shift",
        "Fraud",
        "Proof of chip-and-PIN verification.",
    ),
    (
        "mastercard",
        "4999",
        "Domestic Chargeback Dispute",
        "Cardholder Disputes",
        "Per domestic rules.",
    ),
]

# (network, dispute category) -> reason code
_VISA_MAP = {
    C.FRAUD_NO_AUTH_CARD_ABSENT: "10.4",
    C.FRAUD_NO_AUTH_CARD_PRESENT: "10.3",
    C.FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT: "10.1",
    C.FRAUD_NOT_RECOGNIZED: "10.4",
    C.PRODUCT_NOT_RECEIVED: "13.1",
    C.PRODUCT_NOT_AS_DESCRIBED: "13.3",
    C.SUBSCRIPTION_CANCELLED: "13.2",
    C.CREDIT_NOT_PROCESSED: "13.6",
    C.DUPLICATE_PROCESSING: "12.6.1",
    C.INCORRECT_AMOUNT: "12.5",
    C.LATE_PRESENTMENT: "12.1",
    C.NO_AUTHORIZATION: "11.3",
}
_MC_MAP = {
    C.FRAUD_NO_AUTH_CARD_ABSENT: "4837",
    C.FRAUD_NO_AUTH_CARD_PRESENT: "4837",
    C.FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT: "4870",
    C.FRAUD_NOT_RECOGNIZED: "4863",
    C.PRODUCT_NOT_RECEIVED: "4855",
    C.PRODUCT_NOT_AS_DESCRIBED: "4853",
    C.SUBSCRIPTION_CANCELLED: "4841",
    C.CREDIT_NOT_PROCESSED: "4860",
    C.DUPLICATE_PROCESSING: "4834",
    C.INCORRECT_AMOUNT: "4831",
    C.LATE_PRESENTMENT: "4842",
    C.NO_AUTHORIZATION: "4808",
}
MAPPINGS: list[tuple[str, str, str]] = [
    (net.value, cat.value, code)
    for net, table in ((N.VISA, _VISA_MAP), (N.MASTERCARD, _MC_MAP))
    for cat, code in table.items()
]

# dispute category -> (accepted evidence categories, requirement category label)
_DOCUMENT_REQUIREMENTS: dict[C, tuple[str, list[E]]] = {
    C.FRAUD_NO_AUTH_CARD_ABSENT: (
        "authorization",
        [
            E.AUTHORIZATION_RECORD,
            E.PRIOR_TRANSACTION_HISTORY,
            E.DIGITAL_ACCESS_LOG,
            E.SHIPPING_PROOF,
        ],
    ),
    C.FRAUD_NO_AUTH_CARD_PRESENT: (
        "authorization",
        [E.RECEIPT, E.AUTHORIZATION_RECORD],
    ),
    C.FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT: (
        "authorization",
        [E.AUTHORIZATION_RECORD, E.RECEIPT],
    ),
    C.FRAUD_NOT_RECOGNIZED: (
        "purchase_proof",
        [E.RECEIPT, E.INVOICE, E.CUSTOMER_COMMUNICATION, E.AUTHORIZATION_RECORD],
    ),
    C.PRODUCT_NOT_RECEIVED: (
        "delivery",
        [E.SHIPPING_PROOF, E.DELIVERY_SIGNATURE, E.DIGITAL_ACCESS_LOG],
    ),
    C.PRODUCT_NOT_AS_DESCRIBED: (
        "terms_and_policies",
        [E.TERMS_AND_POLICIES, E.CUSTOMER_COMMUNICATION, E.INVOICE],
    ),
    C.SUBSCRIPTION_CANCELLED: (
        "cancellation",
        [E.TERMS_AND_POLICIES, E.DIGITAL_ACCESS_LOG, E.CUSTOMER_COMMUNICATION],
    ),
    C.CREDIT_NOT_PROCESSED: ("refund", [E.REFUND_RECORD, E.TERMS_AND_POLICIES]),
    C.DUPLICATE_PROCESSING: ("purchase_proof", [E.RECEIPT, E.INVOICE]),
    C.INCORRECT_AMOUNT: ("purchase_proof", [E.RECEIPT, E.INVOICE]),
    C.LATE_PRESENTMENT: ("authorization", [E.AUTHORIZATION_RECORD, E.RECEIPT]),
    C.NO_AUTHORIZATION: ("authorization", [E.AUTHORIZATION_RECORD]),
}

# dict rows for EvidenceRequirement
EVIDENCE_REQUIREMENTS: list[dict] = []
for _net in (N.VISA, N.MASTERCARD):
    for _cat, (_label, _accepted) in _DOCUMENT_REQUIREMENTS.items():
        for _ev in _accepted:
            EVIDENCE_REQUIREMENTS.append(
                {
                    "code": f"DOC_{_net.value.upper()}_{_cat.value.upper()}_{_ev.value.upper()}",
                    "description": f"Uploaded {_ev.value.replace('_', ' ')} supporting a '{_cat.value.replace('_', ' ')}' defence.",
                    "network": _net.value,
                    "category": _label,
                    "weight": 1,
                    "kind": "document",
                    "evidence_category": _ev.value,
                    "check_name": None,
                    "reason_code": None,
                    "dispute_category": _cat.value,
                }
            )

# Visa Compelling Evidence 3.0 (reason 10.4 only). Mastercard has no formally named CE 3.0.
EVIDENCE_REQUIREMENTS.append(
    {
        "code": "VISA_CE3_PRIOR_TXN_MATCH",
        "description": (
            ">= 2 prior undisputed transactions, 120-365 days before the disputed one, each matching it on "
            ">= 2 of IP address / device ID / account ID / shipping address (one of them IP or device; "
            "shipping address too for physical goods)."
        ),
        "network": "visa",
        "category": "prior_history",
        "weight": 100,
        "kind": "data_check",
        "evidence_category": None,
        "check_name": "ce3_prior_transactions",
        "reason_code": "10.4",
        "dispute_category": None,
    }
)


async def seed_reference_data(db) -> None:
    """Idempotently insert reference data (used by tests and as a manual bootstrap)."""
    from sqlalchemy import select

    from app.models.models import EvidenceRequirement, ReasonCode, ReasonCodeMapping

    existing = {
        (r.network.value, r.code): r for r in (await db.execute(select(ReasonCode))).scalars()
    }
    for net, code, desc, cat, hint in REASON_CODES:
        if (net, code) not in existing:
            rc = ReasonCode(
                network=N(net),
                code=code,
                description=desc,
                category=cat,
                required_evidence_hint=hint,
            )
            db.add(rc)
            existing[(net, code)] = rc
    await db.flush()
    have_maps = {
        (m.network.value, m.dispute_category.value)
        for m in (await db.execute(select(ReasonCodeMapping))).scalars()
    }
    for net, cat, code in MAPPINGS:
        if (net, cat) not in have_maps:
            db.add(
                ReasonCodeMapping(
                    network=N(net),
                    dispute_category=C(cat),
                    reason_code_id=existing[(net, code)].id,
                )
            )
    have_req = set((await db.execute(select(EvidenceRequirement.code))).scalars())
    for row in EVIDENCE_REQUIREMENTS:
        if row["code"] not in have_req:
            db.add(
                EvidenceRequirement(
                    **{
                        **row,
                        "network": N(row["network"]),
                        "kind": RequirementKind(row["kind"]),
                        "evidence_category": E(row["evidence_category"])
                        if row["evidence_category"]
                        else None,
                        "dispute_category": C(row["dispute_category"])
                        if row["dispute_category"]
                        else None,
                    }
                )
            )
    await db.flush()
