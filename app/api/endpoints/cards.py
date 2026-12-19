from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.models.enums import Role
from app.models.models import Card
from app.schemas.schemas import CardOut, TokenizeRequest
from app.services import tokenizer
from app.services.audit import audit

router = APIRouter()


@router.post("/tokenize", response_model=CardOut, status_code=status.HTTP_201_CREATED)
async def tokenize_card(body: TokenizeRequest, response: Response, db: DB, user: CurrentUser) -> Card:
    """Exchange a (mock) PAN for a token. The PAN is encrypted and never returned or logged.
    Re-submitting the same PAN returns the existing token with 200."""
    try:
        card, created = await tokenizer.tokenize(db, user, body.pan, body.exp_month, body.exp_year)
    except tokenizer.TokenizationError as e:
        raise HTTPException(422, str(e)) from None
    if created:
        audit(db, user, "card.tokenize", "card", card.id, brand=card.brand, last4=card.last4)
    else:
        response.status_code = status.HTTP_200_OK
    return card


@router.get("", response_model=list[CardOut])
async def list_cards(db: DB, user: CurrentUser, limit: int = 50, offset: int = 0) -> list[Card]:
    q = select(Card).order_by(Card.created_at.desc()).limit(min(max(limit, 1), 100)).offset(max(offset, 0))
    if user.role != Role.ADMIN:
        q = q.where(Card.owner_id == user.id)
    return list((await db.execute(q)).scalars())


@router.get("/{token}", response_model=CardOut)
async def get_card(token: str, db: DB, user: CurrentUser) -> Card:
    card = await tokenizer.get_card_by_token(db, user, token)
    if card is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Card not found")
    return card
