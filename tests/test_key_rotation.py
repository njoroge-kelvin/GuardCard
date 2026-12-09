import base64
import os

from sqlalchemy import text

from app.core import crypto
from app.core.crypto import Crypto, StaticKeyProvider
from app.db.session import AsyncSessionLocal
from app.services import evidence as evidence_service
from app.services import key_rotation, tokenizer_engine
from tests.conftest import PDF, VISA_PAN, open_dispute, tokenize, upload

K_OLD = base64.b64decode(os.environ["ENCRYPTION_KEYS"].split(":")[1])
K_NEW = b"\x05" * 32


def _use(monkeypatch, c: Crypto):
    for mod in (crypto, key_rotation, tokenizer_engine, evidence_service):
        monkeypatch.setattr(mod, "get_crypto", lambda c=c: c)


async def _key_ids() -> set[str]:
    async with AsyncSessionLocal() as db:
        return set(
            (
                await db.execute(
                    text(
                        "select enc_key_id from card_tokens union all select enc_key_id from evidence"
                    )
                )
            ).scalars()
        )


async def test_rotation_rewraps_cards_and_evidence_and_data_stays_readable(
    client, merchant, monkeypatch
):
    user, h = merchant
    token = await tokenize(client, h)
    d = await open_dispute(client, h, transaction_id="rot1")
    ev = (await upload(client, h, d["id"])).json()
    assert await _key_ids() == {"v1"}

    _use(monkeypatch, Crypto(StaticKeyProvider({"v1": K_OLD, "v2": K_NEW}, "v2")))
    counts = await key_rotation.rotate_keys(AsyncSessionLocal, batch_size=1)
    assert counts == {"card_tokens": 1, "evidence": 1, "remaining_on_old_keys": 0}
    assert await _key_ids() == {"v2"}
    assert (await key_rotation.rotate_keys(AsyncSessionLocal))["card_tokens"] == 0  # idempotent

    _use(monkeypatch, Crypto(StaticKeyProvider({"v2": K_NEW}, "v2")))  # v1 retired from the keyring
    dl = await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=h)
    assert dl.status_code == 200 and dl.content == PDF
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select

        from app.models.models import CardToken

        card = (await db.execute(select(CardToken).where(CardToken.token == token))).scalar_one()
        assert tokenizer_engine.detokenize(
            db, card, user, "post-rotation check"
        ).pan == VISA_PAN.replace(" ", "")


async def test_new_data_uses_the_active_key_after_rotation(client, merchant_h, monkeypatch):
    _use(monkeypatch, Crypto(StaticKeyProvider({"v1": K_OLD, "v2": K_NEW}, "v2")))
    await tokenize(client, merchant_h)
    assert await _key_ids() == {"v2"}


async def test_admin_endpoint_rotates_and_is_audited(client, merchant_h, admin_h, monkeypatch):
    await tokenize(client, merchant_h)
    _use(monkeypatch, Crypto(StaticKeyProvider({"v1": K_OLD, "v2": K_NEW}, "v2")))
    r = await client.post("/admin/rotate-keys", headers=admin_h)
    assert r.status_code == 200 and r.json() == {
        "card_tokens": 1,
        "evidence": 0,
        "remaining_on_old_keys": 0,
    }
    assert await _key_ids() == {"v2"}
    assert (await client.post("/admin/rotate-keys", headers=merchant_h)).status_code == 403
    async with AsyncSessionLocal() as db:
        assert (
            await db.execute(text("select count(*) from audit_log where action = 'keys.rotate'"))
        ).scalar_one() == 1


async def test_rotation_with_no_data_is_a_noop():
    assert await key_rotation.rotate_keys(AsyncSessionLocal) == {
        "card_tokens": 0,
        "evidence": 0,
        "remaining_on_old_keys": 0,
    }


async def test_cli_rotation_prints_the_restart_warning(capsys):
    from app import cli

    await cli.run_rotation(10)
    out = capsys.readouterr().out
    assert "restart every running app instance" in out and "0 record(s) still reference" in out


async def test_create_admin_cli(monkeypatch):
    import pytest

    from app import cli

    await cli.create_admin("Root@Example.com", "a long enough password")
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                text("select role, merchant_id from users where email = 'root@example.com'")
            )
        ).one()
    assert row[0] == "admin" and row[1] is None
    with pytest.raises(SystemExit):
        await cli.create_admin("root@example.com", "a long enough password")  # duplicate
    with pytest.raises(SystemExit):
        await cli.create_admin("short@example.com", "short")
