"""
Транспортный слой аутентификации.

/auth/login — вход по JSON (для фронтенда и мобильного приложения);
/auth/token — тот же вход через форму OAuth2: его вызывает кнопка Authorize в Swagger.
"""
from dataclasses import asdict

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr

from app.api.errors import translate_domain_errors
from app.core.rate_limit import login_rate_limit, refresh_rate_limit
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginSchema(BaseModel):
    """Схема запроса на вход."""
    email: EmailStr
    password: str


class RefreshSchema(BaseModel):
    """Схема запроса с refresh-токеном."""
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(login_rate_limit)])
def login(payload: LoginSchema, service: AuthService = Depends(get_auth_service)):
    """Аутентификация по email и паролю, выдача пары токенов."""
    with translate_domain_errors():
        return asdict(service.login(payload.email, payload.password))


@router.post("/token", response_model=TokenResponse, dependencies=[Depends(login_rate_limit)])
def login_form(
    form: OAuth2PasswordRequestForm = Depends(),
    service: AuthService = Depends(get_auth_service),
):
    """Вход через форму OAuth2 (поле username — это email)."""
    with translate_domain_errors():
        return asdict(service.login(form.username, form.password))


@router.post(
    "/refresh", response_model=TokenResponse, dependencies=[Depends(refresh_rate_limit)]
)
def refresh(payload: RefreshSchema, service: AuthService = Depends(get_auth_service)):
    """
    Обмен refresh-токена на новую пару (ротация). Старый refresh-токен
    после этого недействителен; повторная попытка им воспользоваться
    завершает все сессии пользователя.
    """
    with translate_domain_errors():
        return asdict(service.refresh(payload.refresh_token))


@router.post("/logout")
def logout(payload: RefreshSchema, service: AuthService = Depends(get_auth_service)):
    """Выход: refresh-токен отзывается и больше не обменивается на новые токены."""
    service.logout(payload.refresh_token)
    return {"status": "success"}
