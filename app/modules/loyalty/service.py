"""Administration and customer views for the loyalty program."""
from app.entities.errors import RuleViolationError


class LoyaltyService:
    def __init__(self, repository):
        self.repository = repository

    def account(self, user_id):
        return self.repository.account(user_id)

    def history(self, user_id):
        return self.repository.history(user_id)

    def create_promo(self, values):
        if values["valid_from"] >= values["valid_until"]:
            raise RuleViolationError("Проверьте период действия")
        if values["discount_type"] == "percent" and values["discount_value"] > 100:
            raise RuleViolationError("Процент должен быть не больше 100")
        return self.repository.create_promo(values)
