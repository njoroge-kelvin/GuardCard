import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, CurrentUser
from app.core.security import DUMMY_HASH, create_access_token, hash_password, verify_password
from app.models.enums import Role
from app.models.models import User
from app.schemas.schemas import RegisterRequest, TokenOut, UserOut
from app.services.audit import audit

router = APIRouter()
log = logging.getLogger("guardcard.auth")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: DB) -> User:
    """Self-service merchant registration. Admin accounts are created via the CLI only."""
    user = User(email=body.email.lower(), hashed_password=await asyncio.to_thread(hash_password, body.password), role=Role.MERCHANT)
    try:
        async with db.begin_nested():
            db.add(user)
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    audit(db, user, "user.register", "user", user.id)
    return user


@router.post("/login", response_model=TokenOut)
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DB) -> TokenOut:
    user = (await db.execute(select(User).where(User.email == form.username.lower()))).scalar_one_or_none()
    # Always run one bcrypt verification so response time doesn't reveal whether the account exists.
    ok = await asyncio.to_thread(verify_password, form.password, user.hashed_password if user else DUMMY_HASH)
    if not (user and ok and user.is_active):
        # PCI DSS 10.2: failed logins must be logged. Commit before raising (get_db rolls back on errors).
        audit(db, user, "auth.login_failed", "user", user.id if user else None)
        await db.commit()
        log.warning("failed login attempt")
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"}
        )
    audit(db, user, "auth.login", "user", user.id)
    return TokenOut(access_token=create_access_token(str(user.id), user.role.value))


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user
