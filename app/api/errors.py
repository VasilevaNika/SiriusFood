"""
Перевод доменных ошибок в HTTP-ответы (транспортный слой).

Роутер оборачивает вызов сервиса в `with translate_domain_errors():` —
и любое доменное исключение превращается в HTTPException с нужным кодом.
Так service.py не импортирует fastapi и ничего не знает про коды HTTP.
"""
from contextlib import contextmanager

from fastapi import HTTPException

from app.entities.errors import (
    DomainError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
    UnauthorizedError,
    UpstreamError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

STATUS_CODES: dict[type[DomainError], int] = {
    UnauthorizedError: 401,
    NotFoundError: 404,
    ForbiddenError: 403,
    RuleViolationError: 400,
    # Сбои внутренних сервисов (ЛР № 6): порядок важен — сначала частные случаи.
    UpstreamUnavailableError: 503,
    UpstreamTimeoutError: 504,
    UpstreamError: 502,
}


@contextmanager
def translate_domain_errors():
    try:
        yield
    except DomainError as error:
        status_code = next(
            (code for error_type, code in STATUS_CODES.items() if isinstance(error, error_type)),
            400,
        )
        # Для 401 стандарт требует подсказать клиенту схему аутентификации.
        headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
        # Для 503 подсказываем, когда повторить запрос.
        if getattr(error, "retry_after", None):
            headers = {"Retry-After": str(error.retry_after)}
        raise HTTPException(status_code=status_code, detail=error.message, headers=headers) from error
