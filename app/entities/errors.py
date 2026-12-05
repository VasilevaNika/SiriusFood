"""
Доменные ошибки «Сириус.Еды».

Бизнес-логика сообщает о проблеме, возбуждая одно из этих исключений.
Про HTTP она ничего не знает: какой код ответа вернуть клиенту (404, 400, 403, 401),
решает только транспортный слой — см. app/api/errors.py.
"""


class DomainError(Exception):
    """Базовая ошибка предметной области. message — текст для клиента."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    """Объект (пользователь, блюдо, заказ, доставка) не существует."""


class RuleViolationError(DomainError):
    """Нарушено бизнес-правило: не хватает денег, блюдо недоступно и т. п."""


class ForbiddenError(DomainError):
    """Действие запрещено для этого субъекта, например он заблокирован."""


class AccessDeniedError(ForbiddenError):
    """Пользователь пытается работать с чужим объектом (защита от IDOR)."""

    def __init__(self, message: str = "Доступ запрещён"):
        super().__init__(message)


class UnauthorizedError(DomainError):
    """Личность не подтверждена: неверный пароль, недействительный токен."""


class UpstreamError(DomainError):
    """Внутренний сервис, от которого зависит операция, ответил ошибкой (ЛР № 6)."""


class UpstreamUnavailableError(UpstreamError):
    """
    Внутренний сервис недоступен: не запущен, сеть оборвалась или
    «размыкатель цепи» временно не пускает к нему запросы.
    retry_after — через сколько секунд имеет смысл повторить (если известно).
    """

    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class UpstreamTimeoutError(UpstreamError):
    """Внутренний сервис не ответил за отведённое время (deadline)."""
