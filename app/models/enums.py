import enum


class Role(str, enum.Enum):
    ADMIN = "admin"
    MERCHANT_USER = "merchant_user"


class Network(str, enum.Enum):
    VISA = "visa"
    MASTERCARD = "mastercard"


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
