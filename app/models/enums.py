import enum


class Role(str, enum.Enum):
    ADMIN = "admin"
    MERCHANT_USER = "merchant_user"


class Network(str, enum.Enum):
    VISA = "visa"
    MASTERCARD = "mastercard"
