"""Concurrency / volume checks: no shared mutable state, no nonce reuse, no lost writes."""

import asyncio

from sqlalchemy import func, select

from app.db.session import AsyncSessionLocal
from app.models.models import AuditLog, CardToken
from app.services import tokenizer_engine as tk
from tests.conftest import tokenize


def _pan(n: int) -> str:
    body = f"411111{n:09d}"
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return body + str((10 - total % 10) % 10)


async def test_many_concurrent_tokenize_calls_are_all_correct(client, merchant_h):
    n = 60
    pans = [_pan(i) for i in range(n)]
    results = await asyncio.gather(*(tokenize(client, merchant_h, pan) for pan in pans))
    assert len(set(results)) == n
    async with AsyncSessionLocal() as db:
        cards = (await db.execute(select(CardToken))).scalars().all()
        assert len(cards) == n
        assert len({c.enc_nonce for c in cards}) == n  # AES-GCM nonces never repeat
        assert len({c.enc_wrapped_dek for c in cards}) == n  # one data key per record
        assert len({c.fingerprint for c in cards}) == n
        from app.models.models import User

        actor = (await db.execute(select(User))).scalars().first()
        recovered = {tk.detokenize(db, c, actor, "load-test").pan for c in cards}
        assert recovered == set(pans)
        audited = (
            await db.execute(
                select(func.count()).select_from(AuditLog).where(AuditLog.action == "card.tokenize")
            )
        ).scalar_one()
        assert audited == n


async def test_concurrent_tokenize_of_the_same_card_yields_one_token(client, merchant_h):
    results = await asyncio.gather(*(tokenize(client, merchant_h, _pan(7)) for _ in range(20)))
    assert len(set(results)) == 1
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(func.count()).select_from(CardToken))).scalar_one() == 1
