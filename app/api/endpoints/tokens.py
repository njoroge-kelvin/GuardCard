from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, MerchantUser
from app.core.rate_limit import limiter, tokenize_limit
from app.models.enums import Role
from app.models.models import CardToken
from app.schemas.schemas import CardTokenOut, TokenizeRequest
from app.services import tokenizer_engine as tokenizer
from app.services.audit import audit

router = APIRouter()


@router.post(
    "/tokenize",
    response_model=CardTokenOut,
    status_code=status.HTTP_201_CREATED,
    summary="Exchange a (mock) PAN for a token",
    responses={
        200: {
            "description": "This PAN was already tokenised for the merchant; the existing token is returned."
        }
    },
)
@limiter.limit(tokenize_limit)
async def tokenize_card(
    request: Request,
    response: Response,
    body: TokenizeRequest,
    db: DB,
    user: MerchantUser,
) -> CardToken:
    """The PAN is validated (Luhn, brand, expiry), encrypted with AES-256-GCM and never returned, logged or
    stored in the clear. CVV/CVC is rejected. Only the token, brand, BIN and last 4 digits come back."""
    try:
        card, created = await tokenizer.tokenize(db, user, body.pan, body.exp_month, body.exp_year)
    except tokenizer.TokenizationError as e:
        raise HTTPException(422, str(e)) from None
    if created:
        audit(
            db,
            user,
            "card.tokenize",
            "card_token",
            card.id,
            brand=card.brand,
            last4=card.last4,
        )
    else:
        response.status_code = status.HTTP_200_OK
    return card


@router.get("/tokens", response_model=list[CardTokenOut], summary="List card tokens")
async def list_tokens(
    db: DB,
    user: CurrentUser,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[CardToken]:
    q = select(CardToken).order_by(CardToken.created_at.desc()).limit(limit).offset(offset)
    if user.role != Role.ADMIN:
        q = q.where(CardToken.merchant_id == user.merchant_id)
    return list((await db.execute(q)).scalars())


@router.get("/tokens/{token}", response_model=CardTokenOut, summary="Get one card token")
async def get_token(token: str, db: DB, user: CurrentUser) -> CardToken:
    card = await tokenizer.get_card_by_token(db, user, token)
    if card is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Card token not found")
    return card
