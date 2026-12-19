from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.models.enums import ClaimType, Network
from app.schemas.schemas import ReasonCodeOut
from app.services.reason_codes import list_reason_codes, resolve_reason_code

router = APIRouter()


@router.get("", response_model=list[ReasonCodeOut])
async def reason_codes(_: CurrentUser, network: Network | None = None) -> list[ReasonCodeOut]:
    return [ReasonCodeOut(**rc.__dict__) for rc in list_reason_codes(network)]


@router.get("/resolve", response_model=ReasonCodeOut)
async def resolve(_: CurrentUser, network: Network, claim_type: ClaimType) -> ReasonCodeOut:
    """Which code would be assigned for this claim on this network."""
    return ReasonCodeOut(**resolve_reason_code(network, claim_type).__dict__)
