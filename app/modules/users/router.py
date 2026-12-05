"""
Транспортный слой модуля users.
"""
from fastapi import APIRouter, Depends, HTTPException

from app.api.errors import translate_domain_errors
from app.core.dependencies import get_current_user, require_role
from app.core.rate_limit import register_rate_limit
from app.entities import Role, User
from app.modules.users.dependencies import get_user_service
from app.modules.users.service import UserService
from app.schemas import BlockUpdate, RoleUpdate, UserCreate, UserProfile

router = APIRouter()

MIN_PHONE_LENGTH = 10


@router.post("/register", dependencies=[Depends(register_rate_limit)])
def register_user(payload: UserCreate, service: UserService = Depends(get_user_service)):
    # Формат email уже проверил Pydantic (EmailStr), длину телефона проверяем здесь —
    # это техническая валидация. Уникальность email — бизнес-правило, она в сервисе.
    if payload.phone and len(payload.phone) < MIN_PHONE_LENGTH:
        raise HTTPException(status_code=400, detail="Некорректный формат номера телефона")

    with translate_domain_errors():
        user = service.register(
            email=payload.email,
            password=payload.password,
            phone=payload.phone,
        )

    return {"status": "success", "user_id": user.id, "email": user.email}


@router.get("/me", response_model=UserProfile)
def my_profile(
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
):
    with translate_domain_errors():
        return service.get_profile(current_user.id)


@router.post("/{user_id}/topup")
def top_up_balance(
    user_id: int,
    amount: float,
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
):
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Сумма пополнения должна быть положительной")

    # Чужой user_id → 403: проверка владельца выполняется в UserService.
    with translate_domain_errors():
        new_balance = service.top_up(user_id, amount, current_user)

    return {"status": "success", "new_balance": new_balance}


@router.patch("/{user_id}/role", response_model=UserProfile)
def change_role(
    user_id: int,
    payload: RoleUpdate,
    current_user: User = Depends(require_role(Role.ADMIN)),
    service: UserService = Depends(get_user_service),
):
    with translate_domain_errors():
        return service.change_role(user_id, payload.role, current_user)


@router.patch("/{user_id}/block", response_model=UserProfile)
def block_user(
    user_id: int,
    payload: BlockUpdate,
    current_user: User = Depends(require_role(Role.ADMIN)),
    service: UserService = Depends(get_user_service),
):
    with translate_domain_errors():
        return service.set_blocked(user_id, payload.is_blocked, current_user)
