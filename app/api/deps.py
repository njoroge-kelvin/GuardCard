import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_access_token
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
        status.HTTP_401_UNAUTHORIZED, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise unauthorized
    try:
        user_id = uuid.UUID(payload["sub"])
    except ValueError:
        raise unauthorized from None
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


async def load_dispute(db: AsyncSession, user: User, dispute_id: uuid.UUID, *, lock: bool = False) -> Dispute:
    """Fetch a dispute the user may access. Other merchants' disputes look like 404s (no existence leak)."""
    q = select(Dispute).where(Dispute.id == dispute_id).execution_options(populate_existing=True)
    if user.role != Role.ADMIN:
        q = q.where(Dispute.owner_id == user.id)
    if lock:
        # `of=` is required: the joined card eager-load is an outer join, and Postgres cannot lock its nullable side.
        q = q.with_for_update(of=Dispute)
    dispute = (await db.execute(q)).scalar_one_or_none()
    if dispute is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dispute not found")
    return dispute
