import uuid
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_token
from app.db.session import get_db
from app.models.enums import Role
from app.models.models import Dispute, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_PREFIX}/auth/login")

# scope="function": the session is committed/rolled back when the endpoint returns but BEFORE the
# response is sent. With the default ("request") scope the commit runs after the client already
# has its 2xx, so a failed commit would be reported as success.
DB = Annotated[AsyncSession, Depends(get_db, scope="function")]


async def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: DB) -> User:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    claims = decode_token(token, "access")  # refresh tokens are not accepted here
    if claims is None:
        raise unauthorized
    try:
        user_id = uuid.UUID(claims["sub"])
    except ValueError:
        raise unauthorized from None
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: Role) -> Callable[..., Coroutine[Any, Any, User]]:
    """Dependency factory: 403 unless the authenticated user has one of ``roles``.

    Usage: ``user: Annotated[User, Depends(require_role(Role.ADMIN))]``
    """
    allowed = frozenset(roles)

    async def _dependency(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "You do not have permission to perform this action",
            )
        return user

    return _dependency


AdminUser = Annotated[User, Depends(require_role(Role.ADMIN))]


async def _merchant_user(user: CurrentUser) -> User:
    if user.merchant_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action requires a merchant account")
    return user


MerchantUser = Annotated[User, Depends(_merchant_user)]


async def load_dispute(
    db: AsyncSession, user: User, dispute_id: uuid.UUID, *, lock: bool = False
) -> Dispute:
    """Fetch a dispute the user may access. Other merchants' disputes look like 404s (no existence leak)."""
    q = select(Dispute).where(Dispute.id == dispute_id).execution_options(populate_existing=True)
    if user.role != Role.ADMIN:
        q = q.where(Dispute.merchant_id == user.merchant_id)
    if lock:
        # `of=` is required: the joined eager-loads are outer joins, and Postgres cannot lock their nullable side.
        q = q.with_for_update(of=Dispute)
    dispute = (await db.execute(q)).scalar_one_or_none()
    if dispute is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dispute not found")
    return dispute
