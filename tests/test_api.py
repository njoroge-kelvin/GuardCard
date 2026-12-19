import base64
import glob
import json
import os

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from tests.conftest import MC_PAN, PASSWORD, PDF, VISA_PAN, dispute_body, open_dispute, tokenize


async def upload(client, h, dispute_id, category="receipt", name="receipt.pdf", data=PDF):
    return await client.post(
        f"/disputes/{dispute_id}/evidence", headers=h,
        data={"category": category}, files={"file": (name, data, "application/pdf")},
    )


# --- auth ---------------------------------------------------------------------------
async def test_register_login_me(client):
    r = await client.post("/auth/register", json={"email": "New@Example.com", "password": PASSWORD})
    assert r.status_code == 201 and r.json()["role"] == "merchant" and r.json()["email"] == "new@example.com"
    assert "password" not in r.text and "hashed" not in r.text

    r = await client.post("/auth/login", data={"username": "new@example.com", "password": PASSWORD})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get("/auth/me", headers=h)).json()["email"] == "new@example.com"


async def test_register_rejects_duplicates_weak_passwords_and_admin_role(client):
    body = {"email": "a@example.com", "password": PASSWORD}
    assert (await client.post("/auth/register", json=body)).status_code == 201
    assert (await client.post("/auth/register", json=body)).status_code == 409
    assert (await client.post("/auth/register", json={"email": "b@example.com", "password": "short"})).status_code == 422
    # privilege escalation via mass assignment is rejected outright
    r = await client.post("/auth/register", json={**body, "email": "c@example.com", "role": "admin"})
    assert r.status_code == 422


async def test_login_failures_are_uniform_and_audited(client):
    await client.post("/auth/register", json={"email": "a@example.com", "password": PASSWORD})
    bad_pw = await client.post("/auth/login", data={"username": "a@example.com", "password": "wrong-password!"})
    no_user = await client.post("/auth/login", data={"username": "ghost@example.com", "password": "wrong-password!"})
    assert bad_pw.status_code == no_user.status_code == 401
    assert bad_pw.json() == no_user.json()
    async with AsyncSessionLocal() as db:
        n = (await db.execute(text("select count(*) from audit_logs where action='auth.login_failed'"))).scalar_one()
    assert n == 2  # persisted even though the request errored


async def test_endpoints_require_authentication(client):
    for method, path in [("get", "/disputes"), ("get", "/cards"), ("get", "/auth/me"), ("get", "/reason-codes")]:
        assert (await getattr(client, method)(path)).status_code == 401
    assert (await client.get("/disputes", headers={"Authorization": "Bearer garbage"})).status_code == 401
    assert (await client.get("/health")).status_code == 200


async def test_deactivated_user_token_stops_working(client, merchant):
    user, h = merchant
    assert (await client.get("/auth/me", headers=h)).status_code == 200
    async with AsyncSessionLocal() as db:
        await db.execute(text("update users set is_active = false"))
        await db.commit()
    assert (await client.get("/auth/me", headers=h)).status_code == 401


# --- tokenization / PCI properties -----------------------------------------------------
async def test_tokenize_returns_token_without_pan(client, merchant_h):
    r = await client.post("/cards/tokenize", json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099}, headers=merchant_h)
    assert r.status_code == 201
    body = r.json()
    assert body["token"].startswith("tok_") and body["brand"] == "visa" and body["last4"] == "1111"
    assert "4111111111111111" not in r.text and "pan" not in body


async def test_tokenize_is_idempotent_per_owner(client, merchant_h, other_h):
    t1 = await tokenize(client, merchant_h)
    r = await client.post("/cards/tokenize", json={"pan": "4111-1111-1111-1111", "exp_month": 1, "exp_year": 2099}, headers=merchant_h)
    assert r.status_code == 200 and r.json()["token"] == t1
    assert await tokenize(client, other_h) != t1  # tokens are not shared across merchants


async def test_no_plaintext_pan_anywhere_at_rest(client, merchant_h):
    await tokenize(client, merchant_h)
    await tokenize(client, merchant_h, MC_PAN)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("select * from cards"))).mappings().all()
    assert len(rows) == 2
    for pan in ("4111111111111111", MC_PAN):
        needle = pan.encode()
        for row in rows:
            for v in row.values():
                blob = v if isinstance(v, bytes) else str(v).encode()
                assert needle not in blob and base64.b64encode(needle) not in blob
    assert all(r["last4"] in ("1111", "4444") for r in rows)


@pytest.mark.parametrize(
    "payload",
    [
        {"pan": "4111111111111112", "exp_month": 12, "exp_year": 2099},  # bad Luhn
        {"pan": "378282246310005", "exp_month": 12, "exp_year": 2099},  # Amex unsupported
        {"pan": VISA_PAN, "exp_month": 13, "exp_year": 2099},
        {"pan": VISA_PAN, "exp_month": 1, "exp_year": 2020},  # expired
        {"pan": "not-a-card-number", "exp_month": 1, "exp_year": 2099},
    ],
)
async def test_tokenize_rejects_invalid_cards(client, merchant_h, payload):
    r = await client.post("/cards/tokenize", json=payload, headers=merchant_h)
    assert r.status_code == 422


async def test_cvv_is_refused_and_validation_errors_never_echo_input(client, merchant_h):
    r = await client.post(
        "/cards/tokenize", headers=merchant_h,
        json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099, "cvv": "123"},
    )
    assert r.status_code == 422
    assert "123" not in r.text and "4111" not in r.text
    assert "cvv" in json.dumps(r.json()["detail"][0]["loc"])

    r = await client.post("/cards/tokenize", headers=merchant_h, json={"pan": "4111111111111111", "exp_month": "x", "exp_year": 2099})
    assert r.status_code == 422 and "4111111111111111" not in r.text and "input" not in r.text


async def test_cards_are_isolated_between_merchants(client, merchant_h, other_h):
    token = await tokenize(client, merchant_h)
    assert (await client.get(f"/cards/{token}", headers=merchant_h)).status_code == 200
    assert (await client.get(f"/cards/{token}", headers=other_h)).status_code == 404
    assert (await client.get("/cards", headers=other_h)).json() == []
    r = await client.post("/disputes", json=dispute_body(token), headers=other_h)
    assert r.status_code == 404


async def test_responses_carry_security_headers(client):
    r = await client.get("/health")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"


# --- disputes ------------------------------------------------------------------------
async def test_create_dispute_maps_reason_code_by_network(client, merchant_h):
    v = await open_dispute(client, merchant_h, VISA_PAN, claim_type="unauthorized_card_absent", transaction_id="t1")
    m = await open_dispute(client, merchant_h, MC_PAN, claim_type="unauthorized_card_absent", transaction_id="t2")
    assert (v["network"], v["reason_code"]) == ("visa", "10.4")
    assert (m["network"], m["reason_code"]) == ("mastercard", "4837")
    assert v["status"] == "open" and v["currency"] == "USD" and v["card_last4"] == "1111"
    assert [e["to_status"] for e in v["events"]] == ["open"]


async def test_duplicate_dispute_for_transaction_conflicts(client, merchant_h):
    token = await tokenize(client, merchant_h)
    assert (await client.post("/disputes", json=dispute_body(token), headers=merchant_h)).status_code == 201
    assert (await client.post("/disputes", json=dispute_body(token), headers=merchant_h)).status_code == 409


@pytest.mark.parametrize(
    "over",
    [{"amount_minor": 0}, {"amount_minor": -5}, {"currency": "usdx"}, {"claim_type": "nope"},
     {"transaction_date": "2999-01-01"}, {"unexpected": 1}],
)
async def test_create_dispute_validation(client, merchant_h, over):
    token = await tokenize(client, merchant_h)
    r = await client.post("/disputes", json=dispute_body(token, **over), headers=merchant_h)
    assert r.status_code == 422


async def test_dispute_isolation_between_merchants(client, merchant_h, other_h, admin_h):
    d = await open_dispute(client, merchant_h)
    for call in (
        client.get(f"/disputes/{d['id']}", headers=other_h),
        client.get(f"/disputes/{d['id']}/validation", headers=other_h),
        client.post(f"/disputes/{d['id']}/accept", json={}, headers=other_h),
        upload(client, other_h, d["id"]),
    ):
        assert (await call).status_code == 404
    assert (await client.get("/disputes", headers=other_h)).json()["total"] == 0
    assert (await client.get("/disputes", headers=admin_h)).json()["total"] == 1
    assert (await client.get(f"/disputes/{d['id']}", headers=admin_h)).status_code == 200


async def test_listing_filters_and_paginates(client, merchant_h):
    for i in range(3):
        await open_dispute(client, merchant_h, transaction_id=f"t{i}")
    page = (await client.get("/disputes?limit=2", headers=merchant_h)).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert (await client.get("/disputes?status=won", headers=merchant_h)).json()["total"] == 0
    assert (await client.get("/disputes?limit=1000", headers=merchant_h)).status_code == 422


async def test_full_lifecycle_open_review_won(client, merchant_h, admin_h):
    d = await open_dispute(client, merchant_h)
    did = d["id"]

    # cannot submit without evidence; response explains what's missing
    r = await client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["validation"]["ready"] is False and "shipping_proof" in detail["validation"]["documentary"]["detail"]

    assert (await upload(client, merchant_h, did, "shipping_proof", "tracking.pdf")).status_code == 201
    assert (await client.get(f"/disputes/{did}/validation", headers=merchant_h)).json()["ready"] is True

    r = await client.post(f"/disputes/{did}/submit", json={"note": "see tracking"}, headers=merchant_h)
    assert r.status_code == 200 and r.json()["status"] == "under_review"

    # merchants cannot pick the outcome; admins can; terminal afterwards
    assert (await client.post(f"/disputes/{did}/resolve", json={"outcome": "won"}, headers=merchant_h)).status_code == 403
    assert (await client.post(f"/disputes/{did}/resolve", json={"outcome": "open"}, headers=admin_h)).status_code == 422
    r = await client.post(f"/disputes/{did}/resolve", json={"outcome": "won", "note": "issuer accepted"}, headers=admin_h)
    assert r.status_code == 200 and r.json()["status"] == "won" and r.json()["resolved_at"]
    assert [e["to_status"] for e in r.json()["events"]] == ["open", "under_review", "won"]

    assert (await client.post(f"/disputes/{did}/resolve", json={"outcome": "lost"}, headers=admin_h)).status_code == 409
    assert (await client.post(f"/disputes/{did}/accept", json={}, headers=merchant_h)).status_code == 409
    assert (await client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h)).status_code == 409


async def test_resolve_requires_under_review(client, merchant_h, admin_h):
    d = await open_dispute(client, merchant_h)
    r = await client.post(f"/disputes/{d['id']}/resolve", json={"outcome": "won"}, headers=admin_h)
    assert r.status_code == 409


async def test_accept_liability_loses_dispute(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    r = await client.post(f"/disputes/{d['id']}/accept", json={}, headers=merchant_h)
    assert r.status_code == 200 and r.json()["status"] == "lost"


async def test_expired_deadline_blocks_submission(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    await upload(client, merchant_h, d["id"], "shipping_proof")
    async with AsyncSessionLocal() as db:
        await db.execute(text("update disputes set response_due_at = '2020-01-01 00:00:00'"))
        await db.commit()
    r = await client.post(f"/disputes/{d['id']}/submit", json={}, headers=merchant_h)
    assert r.status_code == 409 and "deadline" in r.json()["detail"]


async def test_visa_ce3_path_submits_without_documents(client, merchant_h):
    d = await open_dispute(
        client, merchant_h, claim_type="unauthorized_card_absent",
        transaction_date="2026-06-01",
        transaction_signals={"ip_address": "203.0.113.7", "device_id": "dev-1"},
    )
    did = d["id"]
    assert (await client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h)).status_code == 422

    priors = [
        {"transaction_id": "old1", "date": "2025-12-01", "ip_address": "203.0.113.7", "device_id": "dev-1"},
        {"transaction_id": "old2", "date": "2025-11-01", "ip_address": "203.0.113.7", "device_id": "dev-1"},
    ]
    r = await client.put(f"/disputes/{did}/prior-transactions", json={"prior_transactions": priors}, headers=merchant_h)
    assert r.status_code == 200
    v = (await client.get(f"/disputes/{did}/validation", headers=merchant_h)).json()
    assert v["ready"] and v["compelling_evidence_3_0"]["applicable"] and v["compelling_evidence_3_0"]["satisfied"]
    assert (await client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h)).json()["status"] == "under_review"
    # locked after submission
    r = await client.put(f"/disputes/{did}/prior-transactions", json={"prior_transactions": []}, headers=merchant_h)
    assert r.status_code == 409


async def test_mastercard_gets_no_ce3(client, merchant_h):
    d = await open_dispute(client, merchant_h, MC_PAN, claim_type="unauthorized_card_absent")
    v = (await client.get(f"/disputes/{d['id']}/validation", headers=merchant_h)).json()
    assert v["compelling_evidence_3_0"]["applicable"] is False


# --- evidence -------------------------------------------------------------------------
async def test_evidence_roundtrip_is_encrypted_at_rest(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    secret = PDF + b"SENSITIVE-CUSTOMER-NAME-JANE-DOE"
    r = await upload(client, merchant_h, d["id"], "shipping_proof", "../../etc/passwd.pdf", secret)
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["original_filename"] == "passwd.pdf" and ev["content_type"] == "application/pdf"

    files = [f for f in glob.glob(os.path.join(settings.EVIDENCE_LOCAL_DIR, "**", "*"), recursive=True) if os.path.isfile(f)]
    assert len(files) == 1
    assert b"SENSITIVE-CUSTOMER-NAME" not in open(files[0], "rb").read()
    assert (os.stat(files[0]).st_mode & 0o077) == 0  # owner-only permissions

    dl = await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=merchant_h)
    assert dl.status_code == 200 and dl.content == secret
    assert dl.headers["content-disposition"].startswith("attachment")


async def test_evidence_download_is_access_controlled(client, merchant_h, other_h):
    d = await open_dispute(client, merchant_h)
    ev = (await upload(client, merchant_h, d["id"])).json()
    assert (await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=other_h)).status_code == 404


async def test_evidence_rejects_bad_files(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    assert (await upload(client, merchant_h, did, name="x.exe", data=b"MZ\x90\x00")).status_code == 422
    assert (await upload(client, merchant_h, did, name="x.pdf", data=b"<html>not a pdf</html>")).status_code == 422
    assert (await upload(client, merchant_h, did, data=b"")).status_code == 422
    assert (await upload(client, merchant_h, did, data=PDF + b"0" * settings.EVIDENCE_MAX_FILE_BYTES)).status_code == 413
    assert (await upload(client, merchant_h, did, category="bogus")).status_code == 422
    assert (await upload(client, merchant_h, did, name="log.txt", data=b"GET /download 200\n")).status_code == 201


async def test_evidence_duplicates_and_post_submission_uploads_are_refused(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    assert (await upload(client, merchant_h, did, "shipping_proof")).status_code == 201
    assert (await upload(client, merchant_h, did, "shipping_proof")).status_code == 409
    assert len(glob.glob(os.path.join(settings.EVIDENCE_LOCAL_DIR, "**", "*"), recursive=True)) >= 1
    await client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h)
    assert (await upload(client, merchant_h, did, "shipping_proof", data=PDF + b"x")).status_code == 409


# --- audit ----------------------------------------------------------------------------
async def test_audit_trail_records_actions_without_secrets(client, merchant_h):
    d = await open_dispute(client, merchant_h)
    ev = (await upload(client, merchant_h, d["id"], "shipping_proof")).json()
    await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=merchant_h)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("select action, detail from audit_logs"))).all()
    actions = {r[0] for r in rows}
    assert {"card.tokenize", "dispute.create", "evidence.upload", "evidence.download"} <= actions
    blob = json.dumps([r[1] for r in rows if isinstance(r[1], dict)] + [str(r[1]) for r in rows])
    assert "4111111111111111" not in blob and "tok_" not in blob


async def test_reason_code_catalogue(client, merchant_h):
    r = await client.get("/reason-codes?network=visa", headers=merchant_h)
    assert r.status_code == 200 and "10.4" in {c["code"] for c in r.json()}
    r = await client.get("/reason-codes/resolve?network=mastercard&claim_type=unauthorized_card_absent", headers=merchant_h)
    assert r.json()["code"] == "4837"
    assert (await client.get("/reason-codes/resolve?network=amex&claim_type=x", headers=merchant_h)).status_code == 422


# --- startup / CLI --------------------------------------------------------------------
def test_startup_validation_rejects_weak_config(monkeypatch):
    from app.core import crypto

    crypto.validate_security_config()  # test env is valid
    monkeypatch.setattr(settings, "SECRET_KEY", "too-short")
    with pytest.raises(RuntimeError):
        crypto.validate_security_config()
    monkeypatch.setattr(settings, "SECRET_KEY", "x" * 40)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError):
        crypto.validate_security_config()


async def test_key_rotation_cli_rewraps_cards_and_evidence(client, merchant_h, monkeypatch):
    from app import cli
    from app.core import crypto
    from app.core.crypto import Crypto, StaticKeyProvider
    from app.services import tokenizer

    token = await tokenize(client, merchant_h)
    d = await open_dispute(client, merchant_h, transaction_id="rot1")
    ev = (await upload(client, merchant_h, d["id"], "shipping_proof")).json()

    k_old = base64.b64decode(os.environ["ENCRYPTION_KEYS"].split(":")[1])
    new = Crypto(StaticKeyProvider({"v1": k_old, "v2": b"\x05" * 32}, "v2"))
    monkeypatch.setattr(crypto, "get_crypto", lambda: new)
    monkeypatch.setattr(cli, "get_crypto", lambda: new)
    monkeypatch.setattr(tokenizer, "get_crypto", lambda: new)
    from app.services import evidence as evidence_service
    monkeypatch.setattr(evidence_service, "get_crypto", lambda: new)

    await cli.rotate_keys(batch_size=1)
    async with AsyncSessionLocal() as db:
        keys = (await db.execute(text("select enc_key_id from cards union all select enc_key_id from evidence"))).scalars().all()
    assert keys and set(keys) == {"v2"}

    # still readable afterwards; and with v1 dropped from the keyring
    retired = Crypto(StaticKeyProvider({"v2": b"\x05" * 32}, "v2"))
    monkeypatch.setattr(evidence_service, "get_crypto", lambda: retired)
    dl = await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=merchant_h)
    assert dl.status_code == 200 and dl.content == PDF
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        from app.models.models import Card
        card = (await db.execute(select(Card).where(Card.token == token))).scalar_one()
    monkeypatch.setattr(tokenizer, "get_crypto", lambda: retired)
    assert tokenizer.detokenize(card).pan == "4111111111111111"


@pytest.mark.skipif(settings.DATABASE_URL.startswith("sqlite"), reason="needs row-level locking (PostgreSQL)")
async def test_concurrent_conflicting_transitions_only_one_wins(client, merchant_h):
    import asyncio

    d = await open_dispute(client, merchant_h)
    did = d["id"]
    await upload(client, merchant_h, did, "shipping_proof")
    results = await asyncio.gather(
        client.post(f"/disputes/{did}/submit", json={}, headers=merchant_h),
        client.post(f"/disputes/{did}/accept", json={}, headers=merchant_h),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    final = (await client.get(f"/disputes/{did}", headers=merchant_h)).json()
    assert len(final["events"]) == 2  # open + exactly one transition


async def test_commit_failure_is_not_reported_as_success(client, merchant_h, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession

    async def boom(self):
        raise RuntimeError("commit failed")

    monkeypatch.setattr(AsyncSession, "commit", boom)
    import httpx

    transport = httpx.ASGITransport(app=client._transport.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        r = await c.post("/cards/tokenize", json={"pan": VISA_PAN, "exp_month": 12, "exp_year": 2099}, headers=merchant_h)
    assert r.status_code == 500


async def test_unicode_digit_pans_are_rejected_cleanly(client, merchant_h):
    for pan in ("4111111111111\u00b9\u00b9\u00b9", "\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0665\u0664\u0664\u0664\u0664"):
        r = await client.post("/cards/tokenize", json={"pan": pan, "exp_month": 12, "exp_year": 2099}, headers=merchant_h)
        assert r.status_code == 422


async def test_resubmitting_pan_with_new_expiry_updates_it(client, merchant_h):
    from sqlalchemy import select

    from app.models.models import Card
    from app.services import tokenizer

    t = await tokenize(client, merchant_h, year=2090)
    assert await tokenize(client, merchant_h, year=2095) == t
    async with AsyncSessionLocal() as db:
        card = (await db.execute(select(Card).where(Card.token == t))).scalar_one()
    assert tokenizer.detokenize(card).exp_year == 2095


def test_detokenized_card_repr_hides_pan():
    from app.services.tokenizer import CardData

    assert "4111" not in repr(CardData(pan="4111111111111111", exp_month=1, exp_year=2099))


async def test_oversized_request_is_rejected_before_parsing(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    big = b"%PDF-" + b"0" * (settings.EVIDENCE_MAX_FILE_BYTES + 200_000)
    r = await upload(client, merchant_h, did, "shipping_proof", data=big)
    assert r.status_code == 413
