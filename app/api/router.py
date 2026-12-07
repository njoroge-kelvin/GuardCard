from fastapi import APIRouter


api_router = APIRouter()


@api_router.get("/health", tags=["health"], summary="Liveness probe")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
