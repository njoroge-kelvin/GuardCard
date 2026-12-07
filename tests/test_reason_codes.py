import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import AsyncSessionLocal
from app.models.enums import Network
from app.models.models import ReasonCode, ReasonCodeMapping
from app.seed.reference_data import MAPPINGS, REASON_CODES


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


async def test_mapping_table_matches_seed_and_every_mapping_points_at_a_real_code():
    async with AsyncSessionLocal() as db:
        maps = (await db.execute(select(ReasonCodeMapping))).scalars().all()
    assert {(m.network.value, m.dispute_category.value, m.reason_code.code) for m in maps} == set(
        MAPPINGS
    )
