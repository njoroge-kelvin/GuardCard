"""Re-wrap every stored data key under the currently active master key (KEK rotation).

Only the small wrapped data key (DEK) is re-encrypted; card/evidence ciphertext is untouched, so this
is cheap, safe to interrupt and safe to re-run. See docs/KEY_MANAGEMENT.md for the full procedure.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import Envelope, get_crypto
from app.models.models import CardToken, Evidence


async def rotate_keys(
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    batch_size: int = 500,
) -> dict[str, int]:
    """Returns {"card_tokens": n, "evidence": m, "remaining_on_old_keys": 0}. Commits per batch."""
    crypto = get_crypto()
    counts: dict[str, int] = {}
    models: tuple[Any, ...] = (CardToken, Evidence)  # both carry the enc_* envelope columns
    for model in models:
        done = 0
        while True:
            async with session_factory() as db:
                rows = (
                    (
                        await db.execute(
                            select(model)
                            .where(model.enc_key_id != crypto.active_key_id)
                            .limit(batch_size)
                        )
                    )
                    .scalars()
                    .all()
                )
                if not rows:
                    break
                for row in rows:
                    # ciphertext is irrelevant to rewrap(); only the wrapped DEK moves to the new key
                    new = crypto.rewrap(
                        Envelope(row.enc_key_id, row.enc_wrapped_dek, row.enc_nonce, b"")
                    )
                    row.enc_key_id, row.enc_wrapped_dek = new.key_id, new.wrapped_dek
                await db.commit()
                done += len(rows)
        counts[model.__tablename__] = done
    async with session_factory() as db:
        remaining = 0
        for model in models:
            remaining += len(
                (
                    await db.execute(
                        select(model.id).where(model.enc_key_id != crypto.active_key_id)
                    )
                ).all()
            )
    counts["remaining_on_old_keys"] = remaining
    return counts
