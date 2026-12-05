"""Boundary checks designed to detect pricing mutations."""
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.entities.errors import RuleViolationError
from app.modules.loyalty.rules import cash_due, earned, price_after_promo, tier


def test_baseline_point_limit_and_tiers():
    # Исходные проверки трека А, используемые для сравнения до и после.
    with pytest.raises(RuleViolationError, match="50%"):
        cash_due(Decimal(100), Decimal(51), Decimal(100))
    assert cash_due(Decimal(100), Decimal(0), Decimal(-1)) == 100
    assert [tier(n) for n in (299, 300, 1000)] == ["Bronze", "Silver", "Gold"]


@pytest.mark.parametrize(("total", "expected"), [(299, "Bronze"), (300, "Silver"),
                                                 (999, "Silver"), (1000, "Gold")])
def test_level_at_boundary(total, expected):
    assert tier(total) == expected


def test_half_limit_is_inclusive():
    assert cash_due(Decimal("90"), Decimal("45"), Decimal("45")) == Decimal("45")
    with pytest.raises(RuleViolationError, match="50%"):
        cash_due(Decimal("90"), Decimal("45.01"), Decimal("50"))


def test_earning_rounds_down():
    assert earned(Decimal("88.33"), "Bronze") == Decimal("2.64")


def test_promo_start_inclusive_and_end_exclusive():
    start = datetime(2026, 1, 1)
    promo = SimpleNamespace(is_active=True, valid_from=start, valid_until=start + timedelta(hours=1),
                            current_uses=0, max_uses=1, min_order_amount=100, discount_type="percent",
                            discount_value=Decimal("10"))
    assert price_after_promo(Decimal("100"), promo, start) == Decimal("90")
    with pytest.raises(RuleViolationError, match="не действует"):
        price_after_promo(Decimal("100"), promo, promo.valid_until)

@pytest.mark.parametrize(("field", "value", "message"), [
    ("is_active", False, "не действует"),
    ("current_uses", 1, "исчерпан"),
    ("min_order_amount", 101, "меньше минимума"),
])
def test_promo_rejections(field, value, message):
    now = datetime(2026, 1, 1)
    promo = SimpleNamespace(is_active=True, valid_from=now - timedelta(days=1),
                            valid_until=now + timedelta(days=1), current_uses=0,
                            max_uses=1, min_order_amount=100, discount_type="percent",
                            discount_value=Decimal("10"))
    setattr(promo, field, value)
    with pytest.raises(RuleViolationError, match=message):
        price_after_promo(Decimal("100"), promo, now)


def test_fixed_discount_and_zero_floor():
    now = datetime(2026, 1, 1)
    promo = SimpleNamespace(is_active=True, valid_from=now - timedelta(days=1),
                            valid_until=now + timedelta(days=1), current_uses=0,
                            max_uses=1, min_order_amount=0, discount_type="fixed",
                            discount_value=Decimal("20"))
    assert price_after_promo(Decimal("100"), promo, now) == Decimal("80")
    assert price_after_promo(Decimal("10"), promo, now) == Decimal("0")


@pytest.mark.parametrize("points", ["NaN", "-1", "0.001"])
def test_invalid_points(points):
    with pytest.raises(RuleViolationError, match="неотрицательным"):
        cash_due(Decimal("100"), Decimal(points), Decimal("50"))


def test_insufficient_points():
    with pytest.raises(RuleViolationError, match="Недостаточно"):
        cash_due(Decimal("100"), Decimal("10"), Decimal("9"))
