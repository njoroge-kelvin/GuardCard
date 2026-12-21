import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import AsyncSessionLocal
from app.models.enums import DisputeCategory as C
from app.models.enums import Network
from app.models.models import ReasonCode, ReasonCodeMapping
from app.seed.reference_data import MAPPINGS, REASON_CODES
from app.services import reason_code_engine as engine_


async def resolve(network, category):
    async with AsyncSessionLocal() as db:
        return await engine_.resolve_reason_code(db, network, category)


# --- seed / schema (#13) ---------------------------------------------------------------------
async def test_seed_contains_the_headline_codes_and_unique_network_code_pairs():
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(ReasonCode))).scalars().all()
        assert len(rows) == len(REASON_CODES) and len({(r.network, r.code) for r in rows}) == len(
            rows
        )
        by = {(r.network.value, r.code): r for r in rows}
        assert by[("visa", "10.4")].description == "Other Fraud - Card-Absent Environment"
        assert by[("mastercard", "4837")].description == "No Cardholder Authorization"
        assert {r.network for r in rows} == {Network.VISA, Network.MASTERCARD}
        db.add(ReasonCode(network=Network.VISA, code="10.4", description="dup", category="Fraud"))
        with pytest.raises(IntegrityError):
            await db.commit()


def test_visa_and_mastercard_codes_have_their_native_shape():
    for net, code, *_ in REASON_CODES:
        assert ("." in code) if net == "visa" else (code.isdigit() and len(code) == 4)


# --- engine (#15) ------------------------------------------------------------------------------
async def test_headline_mappings_from_readme():
    v, m = (
        await resolve(Network.VISA, C.FRAUD_NO_AUTH_CARD_ABSENT),
        await resolve(Network.MASTERCARD, C.FRAUD_NO_AUTH_CARD_ABSENT),
    )
    assert (v.reason_code.code, v.reason_code.description) == (
        "10.4",
        "Other Fraud - Card-Absent Environment",
    )
    assert (m.reason_code.code, m.reason_code.description) == (
        "4837",
        "No Cardholder Authorization",
    )
    assert not v.needs_manual_review and not m.needs_manual_review


@pytest.mark.parametrize("network", list(Network))
@pytest.mark.parametrize("category", list(C))
async def test_every_category_resolves_on_both_networks(network, category):
    r = await resolve(network, category)
    assert r.reason_code is not None and not r.needs_manual_review and r.checklist_codes


async def test_engine_returns_the_evidence_checklist_reference():
    r = await resolve(Network.VISA, C.FRAUD_NO_AUTH_CARD_ABSENT)
    assert (
        "VISA_CE3_PRIOR_TXN_MATCH" in r.checklist_codes
    )  # reason 10.4 carries the CE 3.0 requirement
    r = await resolve(Network.VISA, C.PRODUCT_NOT_RECEIVED)
    assert "VISA_CE3_PRIOR_TXN_MATCH" not in r.checklist_codes and r.checklist_codes


async def test_unclassified_dispute_needs_manual_review_not_a_silent_default():
    r = await resolve(Network.VISA, None)
    assert r.reason_code is None and r.needs_manual_review and "classified" in r.note


async def test_unmapped_combination_needs_manual_review():
    async with AsyncSessionLocal() as db:
        await db.execute(
            text(
                "delete from reason_code_mappings where network = 'visa' and dispute_category = 'late_presentment'"
            )
        )
        await db.commit()
    r = await resolve(Network.VISA, C.LATE_PRESENTMENT)
    assert (
        r.reason_code is None
        and r.needs_manual_review
        and "No visa reason code is mapped" in r.note
    )


async def test_inactive_code_needs_manual_review():
    async with AsyncSessionLocal() as db:
        (
            await db.execute(
                select(ReasonCode).where(
                    ReasonCode.network == Network.VISA, ReasonCode.code == "12.1"
                )
            )
        ).scalar_one().is_active = False
        await db.commit()
    r = await resolve(Network.VISA, C.LATE_PRESENTMENT)
    assert r.needs_manual_review and "inactive" in r.note


async def test_mapping_table_matches_seed_and_every_mapping_points_at_a_real_code():
    async with AsyncSessionLocal() as db:
        maps = (await db.execute(select(ReasonCodeMapping))).scalars().all()
    assert {(m.network.value, m.dispute_category.value, m.reason_code.code) for m in maps} == set(
        MAPPINGS
    )


# --- API --------------------------------------------------------------------------------------------
async def test_list_and_filter_reason_codes(client, merchant_h):
    r = await client.get("/reason-codes?network=visa", headers=merchant_h)
    assert (
        r.status_code == 200
        and "10.4" in {c["code"] for c in r.json()}
        and {c["network"] for c in r.json()} == {"visa"}
    )
    fraud = (await client.get("/reason-codes?category=fraud", headers=merchant_h)).json()
    assert fraud and {c["category"] for c in fraud} == {"Fraud"}
    assert (await client.get("/reason-codes?network=amex", headers=merchant_h)).status_code == 422


async def test_resolve_endpoint(client, merchant_h):
    r = await client.get(
        "/reason-codes/resolve?network=mastercard&dispute_category=fraud_no_auth_card_absent",
        headers=merchant_h,
    )
    assert r.json()["reason_code"]["code"] == "4837" and r.json()["needs_manual_review"] is False


async def test_admin_can_add_edit_deactivate_and_remap_codes(client, admin_h, merchant_h):
    r = await client.post(
        "/reason-codes",
        json={
            "network": "visa",
            "code": "99.9",
            "description": "Test",
            "category": "Fraud",
        },
        headers=admin_h,
    )
    assert r.status_code == 201
    rid = r.json()["id"]
    assert (
        await client.post(
            "/reason-codes",
            json={
                "network": "visa",
                "code": "99.9",
                "description": "Dup",
                "category": "Fraud",
            },
            headers=admin_h,
        )
    ).status_code == 409

    m = await client.put(
        "/reason-codes/mappings",
        json={
            "network": "visa",
            "dispute_category": "late_presentment",
            "reason_code": "99.9",
        },
        headers=admin_h,
    )
    assert m.status_code == 200 and m.json()["reason_code"]["code"] == "99.9"
    assert (
        await resolve(Network.VISA, C.LATE_PRESENTMENT)
    ).reason_code.code == "99.9"  # no deploy needed

    assert (
        await client.patch(
            f"/reason-codes/{rid}",
            json={"is_active": False, "description": "Renamed"},
            headers=admin_h,
        )
    ).json()["is_active"] is False
    assert (await resolve(Network.VISA, C.LATE_PRESENTMENT)).needs_manual_review
    assert "99.9" not in {
        c["code"] for c in (await client.get("/reason-codes", headers=merchant_h)).json()
    }
    assert "99.9" in {
        c["code"]
        for c in (
            await client.get("/reason-codes?include_inactive=true", headers=merchant_h)
        ).json()
    }
    assert (
        await client.put(
            "/reason-codes/mappings",
            json={
                "network": "visa",
                "dispute_category": "late_presentment",
                "reason_code": "nope",
            },
            headers=admin_h,
        )
    ).status_code == 404
    assert (
        await client.patch("/reason-codes/not-a-uuid", json={}, headers=admin_h)
    ).status_code == 404
