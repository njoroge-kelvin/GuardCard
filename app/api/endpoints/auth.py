import asyncio
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, CurrentUser
from app.core.config import settings
from app.core.rate_limit import limiter, login_limit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    dummy_hash,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.models.enums import Role
from app.models.models import Merchant, User
from app.schemas.schemas import RefreshRequest, RegisterRequest, TokenPair, UserOut
from app.services.audit import audit

router = APIRouter()
log = logging.getLogger("guardcard.auth")


def _pair(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_access_token(str(user.id), user.role.value),
        refresh_token=create_refresh_token(str(user.id), user.role.value),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a merchant account",
)
async def register(body: RegisterRequest, db: DB) -> User:
    """Self-service signup: creates a merchant and its first user. Admin accounts are created via the CLI only."""
    hashed = await asyncio.to_thread(
        hash_password, body.password
    )  # bcrypt is CPU-bound: keep it off the event loop
    merchant = Merchant(name=body.merchant_name)
    user = User(
        email=body.email.lower(),
        hashed_password=hashed,
        role=Role.MERCHANT_USER,
        merchant=merchant,
    )
    try:
        async with db.begin_nested():
            db.add_all([merchant, user])
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    audit(db, user, "user.register", "user", user.id, merchant_id=merchant.id)
    return user


@router.post(
    "/login",
    response_model=TokenPair,
    summary="Exchange credentials for an access + refresh token",
)
@limiter.limit(login_limit)
async def login(
    request: Request,
    response: Response,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DB,
) -> TokenPair:
    user = (
        await db.execute(select(User).where(User.email == form.username.lower()))
    ).scalar_one_or_none()
    # Always run one bcrypt verification so response time doesn't reveal whether the account exists.
    ok = await asyncio.to_thread(
        verify_password, form.password, user.hashed_password if user else dummy_hash()
    )
    if not (user and ok and user.is_active):
        # PCI DSS 10.2: failed logins must be logged. Commit before raising (get_db rolls back on errors).
        audit(db, user, "auth.login_failed", "user", user.id if user else None)
        await db.commit()
        log.warning("failed login attempt")
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if needs_rehash(
        user.hashed_password
    ):  # transparently upgrade the work factor on successful login
        user.hashed_password = await asyncio.to_thread(hash_password, form.password)
    audit(db, user, "auth.login", "user", user.id)
    return _pair(user)


@router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Exchange a refresh token for a new token pair",
)
@limiter.limit(login_limit)
async def refresh(request: Request, response: Response, body: RefreshRequest, db: DB) -> TokenPair:
    """Refresh tokens are stateless JWTs (no server-side revocation list): deactivating the user or
    rotating the JWT signing key invalidates them."""
    claims = decode_token(body.refresh_token, "refresh")
    user = None
    if claims is not None:
        try:
            user = (
                await db.execute(select(User).where(User.id == uuid.UUID(claims["sub"])))
            ).scalar_one_or_none()
        except ValueError:
            user = None
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token")
    audit(db, user, "auth.refresh", "user", user.id)
    return _pair(user)


@router.get("/me", response_model=UserOut, summary="The authenticated user")
async def me(user: CurrentUser) -> User:
    return user
