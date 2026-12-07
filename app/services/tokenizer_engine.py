"""Isolated tokenizer engine.

This is the ONLY module that handles raw PANs. It validates (Luhn, length, brand,
expiry), encrypts the PAN + expiry inside an AES-256-GCM envelope, and returns a
token. CVV/CVC is never accepted or stored (PCI DSS 3.3: no sensitive
authentication data after authorisation).
"""

import json
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import Envelope, fingerprint, get_crypto, get_fingerprint_key
from app.models.enums import Network
from app.models.models import CardToken, User
from app.services.audit import audit


class TokenizationError(ValueError):
    """Validation failure. Messages must never echo the PAN."""


@dataclass(frozen=True)
class CardData:
    pan: str = field(repr=False)  # keep the PAN out of logs, tracebacks and assertion output
    exp_month: int
    exp_year: int


def normalize_pan(raw: str) -> str:
    pan = re.sub(r"[ -]", "", raw)
    # ASCII only: str.isdigit() also accepts superscripts and non-Latin digits, which would
    # crash int() and let one card be tokenised twice under different fingerprints.
    if not re.fullmatch(r"[0-9]+", pan):
        raise TokenizationError("PAN must contain only digits, spaces or dashes")
    return pan


def luhn_valid(pan: str) -> bool:
    if not re.fullmatch(
        "[0-9]+", pan
    ):  # ASCII digits only: int() would accept e.g. Arabic-Indic digits
        return False
    total = 0
    for i, ch in enumerate(reversed(pan)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def detect_brand(pan: str) -> Network | None:
    n = len(pan)
    if pan[0] == "4" and n in (13, 16, 19):
        return Network.VISA
    if n == 16:
        p2, p4 = int(pan[:2]), int(pan[:4])
        if 51 <= p2 <= 55 or 2221 <= p4 <= 2720:
            return Network.MASTERCARD
    return None


def _aad(card_id: uuid.UUID | str) -> bytes:
    return f"card:{card_id}".encode()


async def tokenize(
    db: AsyncSession, user: User, raw_pan: str, exp_month: int, exp_year: int
) -> tuple[CardToken, bool]:
    """Returns (card, created). Re-submitting the same PAN returns the existing token."""
    if user.merchant_id is None:
        raise TokenizationError("Only merchant users can tokenize cards")
    merchant_id = user.merchant_id
    pan = normalize_pan(raw_pan)
    if not 13 <= len(pan) <= 19 or not luhn_valid(pan):
        raise TokenizationError("Invalid card number")
    brand = detect_brand(pan)
    if brand is None:
        raise TokenizationError("Unsupported card brand (only Visa and Mastercard are supported)")
    if not 1 <= exp_month <= 12:
        raise TokenizationError("Invalid expiry month")
    now = datetime.now(UTC)
    if (exp_year, exp_month) < (now.year, now.month):
        raise TokenizationError("Card is expired")

    fp = fingerprint(pan, get_fingerprint_key())
    existing = (
        await db.execute(
            select(CardToken).where(
                CardToken.merchant_id == merchant_id, CardToken.fingerprint == fp
            )
        )
    ).scalar_one_or_none()
    if existing:
        _refresh_expiry(existing, pan, exp_month, exp_year)
        return existing, False

    card = CardToken(
        id=uuid.uuid4(),  # assigned up front: it is bound into the ciphertext as AAD
        merchant_id=merchant_id,
        token="tok_" + secrets.token_urlsafe(24),
        fingerprint=fp,
        brand=brand.value,
        bin=pan[:6],
        last4=pan[-4:],
    )
    payload = json.dumps({"pan": pan, "exp_month": exp_month, "exp_year": exp_year}).encode()
    env = get_crypto().encrypt(payload, _aad(card.id))
    card.enc_key_id, card.enc_wrapped_dek = env.key_id, env.wrapped_dek
    card.enc_nonce, card.enc_ciphertext = env.nonce, env.ciphertext

    try:
        async with db.begin_nested():
            db.add(card)
    except IntegrityError:
        # Concurrent request tokenised the same PAN first.
        existing = (
            await db.execute(
                select(CardToken).where(
                    CardToken.merchant_id == merchant_id, CardToken.fingerprint == fp
                )
            )
        ).scalar_one()
        return existing, False
    return card, True


def _refresh_expiry(card: CardToken, pan: str, exp_month: int, exp_year: int) -> None:
    """Same PAN re-submitted with a different (valid) expiry, e.g. a reissued card: keep the token, update the expiry."""
    if (_decrypt(card).exp_month, _decrypt(card).exp_year) == (exp_month, exp_year):
        return
    payload = json.dumps({"pan": pan, "exp_month": exp_month, "exp_year": exp_year}).encode()
    env = get_crypto().encrypt(payload, _aad(card.id))
    card.enc_key_id, card.enc_wrapped_dek = env.key_id, env.wrapped_dek
    card.enc_nonce, card.enc_ciphertext = env.nonce, env.ciphertext


def _decrypt(card: CardToken) -> CardData:
    env = Envelope(card.enc_key_id, card.enc_wrapped_dek, card.enc_nonce, card.enc_ciphertext)
    return CardData(**json.loads(get_crypto().decrypt(env, _aad(card.id))))


def detokenize(db: AsyncSession, card: CardToken, actor: User, purpose: str) -> CardData:
    """Recover the PAN. Service-level only: deliberately NOT exposed over the HTTP API.

    Every call writes an audit row (who, which token, why) in the caller's transaction. The PAN itself
    is never logged or audited.
    """
    data = _decrypt(card)
    audit(db, actor, "card.detokenize", "card_token", card.id, purpose=purpose)
    return data


async def get_card_by_token(db: AsyncSession, user: User, token: str) -> CardToken | None:
    q = select(CardToken).where(CardToken.token == token)
    if user.role.value != "admin":  # merchants only ever see their own merchant's tokens
        q = q.where(CardToken.merchant_id == user.merchant_id)
    return (await db.execute(q)).scalar_one_or_none()
