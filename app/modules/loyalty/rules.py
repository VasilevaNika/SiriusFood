"""Pricing and point rules, independent of HTTP and SQL."""
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from app.entities.errors import RuleViolationError

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
RATES = {"Bronze": Decimal(".03"), "Silver": Decimal(".05"), "Gold": Decimal(".07")}


def money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def tier(total):
    if total >= 1000:
        return "Gold"
    if total >= 300:
        return "Silver"
    return "Bronze"


def price_after_promo(total, promo, now: datetime):
    if not promo.is_active or not promo.valid_from <= now < promo.valid_until:
        raise RuleViolationError("Промокод не действует")
    if promo.current_uses >= promo.max_uses:
        raise RuleViolationError("Промокод исчерпан")
    if total < promo.min_order_amount:
        raise RuleViolationError("Сумма заказа меньше минимума промокода")
    discount = money(total * promo.discount_value / 100) if promo.discount_type == "percent" else promo.discount_value
    return max(ZERO, total - discount)


def cash_due(total, points, balance):
    if not points.is_finite() or points < 0 or points != money(points):
        raise RuleViolationError("Количество баллов должно быть неотрицательным с точностью до сотых")
    if points and points > balance:
        raise RuleViolationError("Недостаточно баллов")
    if points > total / 2:
        raise RuleViolationError("Баллами можно оплатить до 50% суммы после скидки")
    return total - points


def earned(amount, account_tier):
    return (money(amount) * RATES[account_tier]).quantize(CENT, rounding=ROUND_DOWN)
