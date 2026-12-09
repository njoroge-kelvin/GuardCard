import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import DB, AdminUser
from app.db.session import AsyncSessionLocal
from app.models.models import User
from app.schemas.schemas import KeyRotationOut, UserOut, UserUpdate
from app.services.audit import audit
from app.services.key_rotation import rotate_keys

router = APIRouter()


@router.post(
    "/rotate-keys",
    response_model=KeyRotationOut,
    summary="Re-wrap all data keys under the active master key",
)
async def rotate(db: DB, admin: AdminUser) -> KeyRotationOut:
    """Run after adding a new key to ENCRYPTION_KEYS and making it active (see docs/KEY_MANAGEMENT.md).
    Idempotent; only the wrapped data keys change, never the encrypted payloads."""
    counts = await rotate_keys(AsyncSessionLocal)
    audit(db, admin, "keys.rotate", "encryption_keys", None, **counts)
    return KeyRotationOut(**counts)


@router.patch(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Change a user's role or active flag",
)
async def update_user(user_id: uuid.UUID, body: UserUpdate, db: DB, admin: AdminUser) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and ("role" in changes or changes.get("is_active") is False):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Administrators cannot demote or deactivate themselves",
        )
    if (
        changes.get("role") is not None
        and changes["role"].value != "admin"
        and user.merchant_id is None
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A user without a merchant can only be an administrator",
        )
    before = {k: str(getattr(user, k)) for k in changes}
    for k, v in changes.items():
        setattr(user, k, v)
    audit(
        db,
        admin,
        "user.update",
        "user",
        user.id,
        before=before,
        after={k: str(v) for k, v in changes.items()},
    )
    return user
