import enum


class Role(str, enum.Enum):
    MERCHANT = "merchant"
    ADMIN = "admin"


class Network(str, enum.Enum):
    VISA = "visa"
    MASTERCARD = "mastercard"


class DisputeStatus(str, enum.Enum):
    OPEN = "open"
    UNDER_REVIEW = "under_review"
    WON = "won"
    LOST = "lost"


class ClaimType(str, enum.Enum):
    """Network-agnostic description of what the cardholder is claiming."""

    UNAUTHORIZED_CARD_ABSENT = "unauthorized_card_absent"
    UNAUTHORIZED_CARD_PRESENT = "unauthorized_card_present"
    COUNTERFEIT_EMV_LIABILITY_SHIFT = "counterfeit_emv_liability_shift"
    CARDHOLDER_NOT_RECOGNIZED = "cardholder_not_recognized"
    GOODS_NOT_RECEIVED = "goods_not_received"
    NOT_AS_DESCRIBED_OR_DEFECTIVE = "not_as_described_or_defective"
    CANCELLED_RECURRING = "cancelled_recurring"
    CREDIT_NOT_PROCESSED = "credit_not_processed"
    DUPLICATE_PROCESSING = "duplicate_processing"
    INCORRECT_AMOUNT = "incorrect_amount"
    LATE_PRESENTMENT = "late_presentment"
    NO_AUTHORIZATION = "no_authorization"


class EvidenceCategory(str, enum.Enum):
    RECEIPT = "receipt"
    INVOICE = "invoice"
    SHIPPING_PROOF = "shipping_proof"  # carrier tracking / proof of delivery
    DELIVERY_SIGNATURE = "delivery_signature"
    DIGITAL_ACCESS_LOG = "digital_access_log"  # downloads, logins, usage logs
    CUSTOMER_COMMUNICATION = "customer_communication"
    AUTHORIZATION_RECORD = "authorization_record"  # AVS/CVV result, 3DS, auth log
    TERMS_AND_POLICIES = "terms_and_policies"  # refund / cancellation policy, T&Cs
    PRIOR_TRANSACTION_HISTORY = "prior_transaction_history"
    REFUND_RECORD = "refund_record"
    OTHER = "other"
