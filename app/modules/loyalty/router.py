"""Application API for loyalty balances, operations and promo administration."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.api.errors import translate_domain_errors
from app.core.dependencies import get_current_user, require_role
from app.database import get_db
from app.entities import Role, User
from app.modules.loyalty.repository import LoyaltyRepository
from app.modules.loyalty.service import LoyaltyService

router = APIRouter(prefix="/loyalty", tags=["loyalty"])


class PromoCreate(BaseModel):
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    discount_type: Literal["percent", "fixed"]
    discount_value: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    valid_from: datetime
    valid_until: datetime
    max_uses: int = Field(gt=0)
    min_order_amount: Decimal = Field(default=0, ge=0, max_digits=12, decimal_places=2)

    @field_validator("valid_from", "valid_until")
    @classmethod
    def as_utc(cls, value):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value

def loyalty_service(db: Session = Depends(get_db)) -> LoyaltyService:
    return LoyaltyService(LoyaltyRepository(db))


@router.get("/me")
def account(user: User = Depends(get_current_user), service: LoyaltyService = Depends(loyalty_service)):
    return service.account(user.id)


@router.get("/me/transactions")
def transactions(user: User = Depends(get_current_user), service: LoyaltyService = Depends(loyalty_service)):
    return [
        {"order_id": row.order_id, "type": row.type, "amount": row.amount}
        for row in service.history(user.id)
    ]


@router.post("/promos", status_code=201)
def create_promo(
    payload: PromoCreate,
    _: User = Depends(require_role(Role.ADMIN)),
    service: LoyaltyService = Depends(loyalty_service),
):
    with translate_domain_errors():
        code = service.create_promo(payload.model_dump())
    return {"code": code}
