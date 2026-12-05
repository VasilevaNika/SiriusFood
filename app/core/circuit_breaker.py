"""
Размыкатель цепи (Circuit Breaker) для вызовов внутренних сервисов (ЛР № 6).

Проблема: если микросервис доставки упал, каждый HTTP-запрос к монолиту ждёт
таймаут (несколько секунд), потоки и соединения заняты ожиданием, а упавший
сервис после перезапуска сразу получает лавину накопившихся повторов.

Решение — как автомат в электрощитке:
    CLOSED    — всё работает, вызовы идут к сервису; считаем сбои подряд;
    OPEN      — после failure_threshold сбоев подряд цепь размыкается: вызовы
                сразу получают ошибку, к сервису не идём reset_seconds секунд;
    HALF_OPEN — время вышло: пропускаем ОДИН пробный вызов. Удачный — CLOSED,
                неудачный — снова OPEN.
Сбоем считается только недоступность и таймаут. «Не найдено» или нарушение правила —
нормальный ответ работающего сервиса.
"""
import threading
import time
from collections.abc import Callable

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"


class CircuitBreaker:

    def __init__(self, failure_threshold: int, reset_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state()

    def _state(self) -> str:
        if self._opened_at is None:
            return CLOSED
        if self._clock() - self._opened_at >= self.reset_seconds:
            return HALF_OPEN
        return OPEN

    def allow(self) -> bool:
        """Можно ли сейчас обращаться к сервису."""
        with self._lock:
            state = self._state()
            if state == CLOSED:
                return True
            if state == HALF_OPEN and not self._trial_in_flight:
                self._trial_in_flight = True
                return True
            return False

    def retry_after(self) -> int:
        """Через сколько секунд цепь попробует замкнуться (для заголовка Retry-After)."""
        with self._lock:
            if self._opened_at is None:
                return 0
            return max(1, round(self.reset_seconds - (self._clock() - self._opened_at)))

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._trial_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            self._trial_in_flight = False
            self._failures += 1
            if self._failures >= self.failure_threshold or self._opened_at is not None:
                self._opened_at = self._clock()
