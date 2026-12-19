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
from app.models.models import Card, User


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


def _aad(card_id) -> bytes:
    return f"card:{card_id}".encode()


async def tokenize(db: AsyncSession, owner: User, raw_pan: str, exp_month: int, exp_year: int) -> tuple[Card, bool]:
    """Returns (card, created). Re-submitting the same PAN returns the existing token."""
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
        await db.execute(select(Card).where(Card.owner_id == owner.id, Card.fingerprint == fp))
    ).scalar_one_or_none()
    if existing:
        _refresh_expiry(existing, pan, exp_month, exp_year)
        return existing, False

    card = Card(
        id=uuid.uuid4(),  # assigned up front: it is bound into the ciphertext as AAD
        owner_id=owner.id,
        token="tok_" + secrets.token_urlsafe(24),
        fingerprint=fp,
        brand=brand.value,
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
            await db.execute(select(Card).where(Card.owner_id == owner.id, Card.fingerprint == fp))
        ).scalar_one()
        return existing, False
    return card, True


def _refresh_expiry(card: Card, pan: str, exp_month: int, exp_year: int) -> None:
    """Same PAN re-submitted with a different (valid) expiry, e.g. a reissued card: keep the token, update the expiry."""
    if (detokenize(card).exp_month, detokenize(card).exp_year) == (exp_month, exp_year):
        return
    payload = json.dumps({"pan": pan, "exp_month": exp_month, "exp_year": exp_year}).encode()
    env = get_crypto().encrypt(payload, _aad(card.id))
    card.enc_key_id, card.enc_wrapped_dek = env.key_id, env.wrapped_dek
    card.enc_nonce, card.enc_ciphertext = env.nonce, env.ciphertext


def detokenize(card: Card) -> CardData:
    """Service-level only. Deliberately NOT exposed over the HTTP API."""
    env = Envelope(card.enc_key_id, card.enc_wrapped_dek, card.enc_nonce, card.enc_ciphertext)
    data = json.loads(get_crypto().decrypt(env, _aad(card.id)))
    return CardData(**data)


async def get_card_by_token(db: AsyncSession, owner: User, token: str) -> Card | None:
    q = select(Card).where(Card.token == token)
    if owner.role.value != "admin":
        q = q.where(Card.owner_id == owner.id)
    return (await db.execute(q)).scalar_one_or_none()
