"""Checkout adapter and transactional loyalty ledger."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app import models
from app.entities import OrderStatus
from app.entities.errors import RuleViolationError
from app.modules.loyalty.rules import ZERO, cash_due, earned, price_after_promo, tier


class LoyaltyRepository:
    def __init__(self, db):
        self.db = db

    def create_promo(self, values):
        code = values["code"].upper()
        command = insert(models.PromoCode).values(
            {**values, "code": code, "current_uses": 0, "is_active": True},
        ).on_conflict_do_nothing(index_elements=["code"]).returning(models.PromoCode.code)
        if self.db.scalar(command) is None:
            raise RuleViolationError("Промокод с этим названием уже существует")
        self.db.commit()
        return code

    def quote(self, user_id, total, code, points):
        promo = None
        if code:
            promo = self.db.get(models.PromoCode, code, with_for_update=True)
            if promo is None:
                raise RuleViolationError("Промокод не найден")
            total = price_after_promo(total, promo, datetime.now(timezone.utc).replace(tzinfo=None))
            used = self.db.scalar(select(models.PromoCodeUsage.order_id).where(
                models.PromoCodeUsage.code == code, models.PromoCodeUsage.user_id == user_id,
            ))
            if used is not None:
                raise RuleViolationError("Вы уже применяли этот промокод")

        account = self.db.get(models.LoyaltyAccount, user_id) if points else None
        return cash_due(total, points, account.balance if account else ZERO), promo

    def reserve(self, order_id, user_id, promo, points):
        if promo:
            promo.current_uses += 1
            self.db.add(models.PromoCodeUsage(order_id=order_id, code=promo.code, user_id=user_id))
        if points:
            account = self.db.get(models.LoyaltyAccount, user_id)
            self.post(account, order_id, "spend", -points)

    def lock_account(self, user_id):
        # The user row is also locked by checkout before reading point balances.
        self.db.execute(select(models.User.id).where(models.User.id == user_id).with_for_update())
        account = self.db.get(models.LoyaltyAccount, user_id)
        if account is None:
            account = models.LoyaltyAccount(user_id=user_id, balance=ZERO, total_earned=ZERO, tier="Bronze")
            self.db.add(account)
            self.db.flush()
        return account

    def post(self, account, order_id, kind, amount):
        key = f"{kind}_order_{order_id}"
        if not amount or self.db.get(models.LoyaltyTransaction, key) is not None:
            return
        self.db.add(models.LoyaltyTransaction(
            idempotency_key=key, account_id=account.user_id, order_id=order_id, type=kind, amount=amount,
        ))
        account.balance += amount
        if kind in ("earn", "revoke"):
            account.total_earned += amount
            account.tier = tier(account.total_earned)

    def accrue(self, order):
        if order.status == OrderStatus.CANCELLED:
            return
        account = self.lock_account(order.user_id)
        self.post(account, order.id, "earn", earned(order.amount, account.tier))

    def reverse(self, order):
        account = self.lock_account(order.user_id)
        spent = self.db.get(models.LoyaltyTransaction, f"spend_order_{order.id}")
        credit = self.db.get(models.LoyaltyTransaction, f"earn_order_{order.id}")
        if spent:
            self.post(account, order.id, "refund", -spent.amount)
        if credit:
            self.post(account, order.id, "revoke", -credit.amount)

    def restore_promo(self, order):
        key = ("promo_compensation", f"restore_promo_order_{order.id}")
        if self.db.get(models.ConsumedEvent, key) is not None:
            return
        usage = self.db.get(models.PromoCodeUsage, order.id)
        if usage:
            promo = self.db.get(models.PromoCode, usage.code, with_for_update=True)
            promo.current_uses -= 1
            self.db.delete(usage)
            self.db.add(models.ConsumedEvent(consumer=key[0], event_id=key[1]))

    def account(self, user_id):
        row = self.db.get(models.LoyaltyAccount, user_id)
        if row is None:
            return {"balance": ZERO, "total_earned": ZERO, "tier": "Bronze"}
        return {"balance": row.balance, "total_earned": row.total_earned, "tier": row.tier}

    def history(self, user_id):
        return self.db.scalars(select(models.LoyaltyTransaction).where(
            models.LoyaltyTransaction.account_id == user_id,
        ).order_by(models.LoyaltyTransaction.order_id.desc(), models.LoyaltyTransaction.type)).all()
