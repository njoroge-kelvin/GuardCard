import enum


class Role(str, enum.Enum):
    ADMIN = "admin"
    MERCHANT_USER = "merchant_user"


class Network(str, enum.Enum):
    VISA = "visa"
    MASTERCARD = "mastercard"


class DisputeState(str, enum.Enum):
    OPEN = "open"
    UNDER_REVIEW = "under_review"
    WON = "won"
    LOST = "lost"


class DisputeCategory(str, enum.Enum):
    """What the dispute is about, independent of card network. Produced by the classifier."""

    FRAUD_NO_AUTH_CARD_ABSENT = "fraud_no_auth_card_absent"
    FRAUD_NO_AUTH_CARD_PRESENT = "fraud_no_auth_card_present"
    FRAUD_COUNTERFEIT_EMV_LIABILITY_SHIFT = "fraud_counterfeit_emv_liability_shift"
    FRAUD_NOT_RECOGNIZED = "fraud_not_recognized"
    PRODUCT_NOT_RECEIVED = "product_not_received"
    PRODUCT_NOT_AS_DESCRIBED = "product_not_as_described"
    SUBSCRIPTION_CANCELLED = "subscription_cancelled"
    CREDIT_NOT_PROCESSED = "credit_not_processed"
    DUPLICATE_PROCESSING = "duplicate_processing"
    INCORRECT_AMOUNT = "incorrect_amount"
    LATE_PRESENTMENT = "late_presentment"
    NO_AUTHORIZATION = "no_authorization"


class CardholderReason(str, enum.Enum):
    """What the cardholder told their bank; the merchant-submitted claim field the classifier reads."""

    DID_NOT_AUTHORIZE = "did_not_authorize"
    DO_NOT_RECOGNIZE = "do_not_recognize"
    DID_NOT_RECEIVE = "did_not_receive"
    NOT_AS_DESCRIBED = "not_as_described"
    CANCELLED_SUBSCRIPTION = "cancelled_subscription"
    REFUND_NOT_RECEIVED = "refund_not_received"
    CHARGED_TWICE = "charged_twice"
    WRONG_AMOUNT = "wrong_amount"
    CHARGED_TOO_LATE = "charged_too_late"
    NO_AUTHORIZATION_CODE = "no_authorization_code"
    OTHER = "other"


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


class RequirementKind(str, enum.Enum):
    DOCUMENT = "document"  # satisfied by an uploaded file in `evidence_category`
    DATA_CHECK = (
        "data_check"  # satisfied by a programmatic check over structured data (`check_name`)
    )
