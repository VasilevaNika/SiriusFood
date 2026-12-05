"""
Слой бизнес-логики модуля users. Без fastapi и sqlalchemy.
"""
from app.core.security import hash_password
from app.entities import Role, User
from app.entities.errors import AccessDeniedError, NotFoundError, RuleViolationError
from app.modules.users.repository import UserRepository


class UserService:

    def __init__(self, repository: UserRepository):
        self.repository = repository

    def register(
        self,
        email: str,
        password: str,
        phone: str | None = None,
        role: str = Role.STUDENT,
    ) -> User:
        """
        Регистрирует пользователя с нулевым балансом.
        Пароль сохраняется только в виде bcrypt-хеша. Через API всегда создаётся
        student; другие роли назначает администратор.
        """
        if self.repository.get_by_email(email) is not None:
            raise RuleViolationError("Пользователь с таким email уже зарегистрирован")

        user = self.repository.add(
            User(
                id=None,
                email=email,
                phone=phone,
                role=role,
                password_hash=hash_password(password),
            )
        )
        self.repository.commit()
        return user

    def top_up(self, user_id: int, amount: float, current_user: User) -> float:
        """
        Пополняет баланс и возвращает новое значение баланса.
        Пополнять можно только свой баланс; администратор — любой (защита от IDOR).
        """
        if user_id != current_user.id and not current_user.is_admin:
            raise AccessDeniedError("Можно пополнять только свой баланс")
        user = self._get(user_id)

        # Правила «заблокированному нельзя» и «не больше 50000» живут в сущности User.
        user.top_up(amount)

        self.repository.update_balance(user.id, user.balance)
        self.repository.commit()
        return user.balance

    def get_profile(self, user_id: int) -> User:
        return self._get(user_id)

    def change_role(self, user_id: int, role: str, current_user: User) -> User:
        """Назначает роль. Свою роль менять нельзя — чтобы админ не лишил себя прав."""
        if role not in Role.ALL:
            raise RuleViolationError("Неизвестная роль")
        if user_id == current_user.id:
            raise RuleViolationError("Нельзя изменить собственную роль")
        user = self._get(user_id)
        user.role = role
        self.repository.update_access(user)
        self.repository.commit()
        return user

    def set_blocked(self, user_id: int, is_blocked: bool, current_user: User) -> User:
        """Блокирует или разблокирует пользователя. Себя заблокировать нельзя."""
        if user_id == current_user.id:
            raise RuleViolationError("Нельзя заблокировать самого себя")
        user = self._get(user_id)
        user.is_blocked = is_blocked
        self.repository.update_access(user)
        self.repository.commit()
        return user

    def set_password(self, email: str, password: str) -> None:
        """Задаёт новый пароль (используется CLI администратора)."""
        user = self.repository.get_by_email(email)
        if user is None:
            raise NotFoundError("Пользователь не найден")
        user.password_hash = hash_password(password)
        self.repository.update_access(user)
        self.repository.commit()

    def _get(self, user_id: int) -> User:
        user = self.repository.get_by_id(user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")
        return user
