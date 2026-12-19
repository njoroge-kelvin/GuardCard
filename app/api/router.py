from fastapi import APIRouter

from app.api.endpoints import auth, cards, disputes, reason_codes

api_router = APIRouter()


@api_router.get("/health", tags=["health"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(cards.router, prefix="/cards", tags=["cards"])
api_router.include_router(disputes.router, prefix="/disputes", tags=["disputes"])
api_router.include_router(reason_codes.router, prefix="/reason-codes", tags=["reason-codes"])
