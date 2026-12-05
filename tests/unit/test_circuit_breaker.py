"""Размыкатель цепи: CLOSED -> OPEN -> HALF_OPEN -> CLOSED/OPEN. Время — подставные часы."""
from app.core.circuit_breaker import CLOSED, HALF_OPEN, OPEN, CircuitBreaker


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make() -> tuple[CircuitBreaker, Clock]:
    clock = Clock()
    return CircuitBreaker(failure_threshold=3, reset_seconds=10, clock=clock), clock


def test_opens_after_threshold_failures_in_a_row():
    breaker, _ = make()
    for _ in range(2):
        breaker.record_failure()
    assert breaker.state == CLOSED and breaker.allow()

    breaker.record_failure()

    assert breaker.state == OPEN
    assert breaker.allow() is False
    assert breaker.retry_after() == 10


def test_success_resets_failure_counter():
    breaker, _ = make()
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.state == CLOSED


def test_half_open_lets_exactly_one_trial_call():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure()

    clock.now += 10
    assert breaker.state == HALF_OPEN
    assert breaker.allow() is True
    assert breaker.allow() is False  # второй запрос ждёт итога пробного


def test_successful_trial_closes_circuit():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure()
    clock.now += 10
    breaker.allow()

    breaker.record_success()

    assert breaker.state == CLOSED and breaker.allow()


def test_failed_trial_opens_circuit_again():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure()
    clock.now += 10
    breaker.allow()

    breaker.record_failure()

    assert breaker.state == OPEN
    assert breaker.retry_after() == 10
