import pytest

from app.services import tokenizer_engine as tk


# --- pure helpers ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pan",
    ["4111111111111111", "5555555555554444", "4012888888881881", "2223003122003222"],
)
def test_luhn_accepts_valid(pan):
    assert tk.luhn_valid(pan)


@pytest.mark.parametrize("pan", ["4111111111111112", "5555555555554445", "1234567812345678"])
def test_luhn_rejects_invalid(pan):
    assert not tk.luhn_valid(pan)


def test_brand_detection():
    from app.models.enums import Network

    assert tk.detect_brand("4111111111111111") == Network.VISA
    assert tk.detect_brand("4222222222222") == Network.VISA
    assert tk.detect_brand("5555555555554444") == Network.MASTERCARD
    assert tk.detect_brand("2223003122003222") == Network.MASTERCARD
    assert tk.detect_brand("378282246310005") is None  # Amex unsupported
    assert tk.detect_brand("6011111111111117") is None


def test_normalize_pan_is_ascii_digits_only():
    assert tk.normalize_pan("4111 1111-1111 1111") == "4111111111111111"
    for bad in ("4111abcd", "4111111111111\u00b9\u00b9\u00b9", "\u0665" * 16, ""):
        with pytest.raises(tk.TokenizationError):
            tk.normalize_pan(bad)


def test_card_data_repr_hides_pan():
    assert "4111" not in repr(tk.CardData(pan="4111111111111111", exp_month=1, exp_year=2099))


async def test_table_has_no_pan_like_column_and_is_documented():
    from app.models.models import CardToken as C

    assert "pan" not in {c.name for c in C.__table__.columns} and "cvv" not in {
        c.name for c in C.__table__.columns
    }
    assert "NO column holding a raw PAN" in C.__table__.comment
