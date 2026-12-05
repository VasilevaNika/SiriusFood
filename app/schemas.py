"""
Pydantic-схемы для валидации входных и выходных данных (техническая валидация).
"""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

MIN_PASSWORD_LENGTH = 8
# bcrypt учитывает только первые 72 байта пароля — остальное молча отбросил бы.
MAX_PASSWORD_BYTES = 72


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH)
    phone: str | None = None

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Пароль длиннее {MAX_PASSWORD_BYTES} байт")
        return value


class UserResponse(BaseModel):
    id: int
    email: str
    balance: float

    model_config = ConfigDict(from_attributes=True)


class UserProfile(BaseModel):
    """Профиль текущего пользователя. Хеш пароля наружу не отдаётся."""
    id: int
    email: str
    phone: str | None
    balance: float
    role: str
    is_blocked: bool

    model_config = ConfigDict(from_attributes=True)


class RoleUpdate(BaseModel):
    role: Literal["student", "cook", "courier", "admin"]


class BlockUpdate(BaseModel):
    is_blocked: bool


class MenuItemCreate(BaseModel):
    name: str
    price: float
    category_id: int | None = None


class MenuItemUpdate(BaseModel):
    name: str | None = None
    price: float | None = None
    is_available: bool | None = None
    category_id: int | None = None


class OrderCreate(BaseModel):
    # user_id убран: владельца заказа сервер берёт из JWT, а не из тела запроса.
    item_id: int
    quantity: int
    promo_code: str | None = Field(default=None, max_length=40)
    loyalty_points: Decimal = Field(default=Decimal('0'), ge=0, max_digits=12, decimal_places=2)


class OrderResponse(BaseModel):
    id: int
    item_id: int
    quantity: int
    status: str
    amount: float

    model_config = ConfigDict(from_attributes=True)


class MenuItemResponse(BaseModel):
    id: int
    name: str
    price: float
    is_available: bool
    category_id: int | None = None

    model_config = ConfigDict(from_attributes=True)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class CategoryResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class CategoryMenuResponse(BaseModel):
    """Категория и её блюда."""
    id: int
    name: str
    items: list[MenuItemResponse]


class DeliveryAssign(BaseModel):
    order_id: int
    courier_id: int


class DeliveryResponse(BaseModel):
    id: int
    order_id: int
    courier_id: int | None
    status: str

    model_config = ConfigDict(from_attributes=True)
