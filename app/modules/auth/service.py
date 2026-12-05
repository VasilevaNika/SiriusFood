"""
Слой бизнес-логики аутентификации. Без fastapi и sqlalchemy.
"""
from dataclasses import dataclass

from app.core.jwt import REFRESH, create_access_token, create_refresh_token, decode_token
from app.core.security import burn_password_check, hash_token, verify_password
from app.entities.errors import ForbiddenError
from app.entities.refresh_token import RefreshTokenRecord
from app.modules.auth.exceptions import InvalidCredentialsError, InvalidRefreshTokenError
from app.modules.auth.repository import AuthRepository


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AuthService:

    def __init__(self, repository: AuthRepository):
        self.repository = repository

    def login(self, email: str, password: str) -> TokenPair:
        """Проверяет email и пароль и выдаёт пару токенов."""
        user = self.repository.get_user_by_email(email)
        if user is None:
            # Проверка «вхолостую» уравнивает время ответа для существующих и
            # несуществующих email — перебором нельзя выяснить, кто зарегистрирован.
            burn_password_check(password)
            raise InvalidCredentialsError()
        if not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()
        if user.is_blocked:
            raise ForbiddenError("Пользователь заблокирован")

        pair = self._issue_pair(user.id)
        self.repository.commit()
        return pair

    def refresh(self, refresh_token: str) -> TokenPair:
        """
        Ротация refresh-токена: старый токен отзывается, выдаётся новая пара.

        Каждый refresh-токен годится ровно на один обмен. Если пришёл уже
        использованный (отозванный) токен, значит его копия есть у кого-то ещё —
        у злоумышленника или у самого пользователя, которого обокрали. Понять, кто
        из них кто, нельзя, поэтому сбрасываются все сессии пользователя.
        """
        claims = decode_token(refresh_token, REFRESH)  # подпись, срок, тип → иначе 401
        record = self.repository.get_refresh_token(hash_token(refresh_token))
        if record is None or record.user_id != claims.user_id:
            raise InvalidRefreshTokenError()

        # revoke_refresh_token атомарен: из двух одновременных обменов одного
        # токена успешным будет только один, второй будет считаться повтором.
        if record.is_revoked or not self.repository.revoke_refresh_token(record.id):
            self.repository.revoke_all_refresh_tokens(record.user_id)
            self.repository.commit()
            raise InvalidRefreshTokenError(
                "Refresh-токен уже был использован. Все сессии завершены, войдите заново"
            )

        user = self.repository.get_user_by_id(record.user_id)
        if user is None:
            raise InvalidRefreshTokenError()
        if user.is_blocked:
            self.repository.commit()  # старый токен всё равно отозван
            raise ForbiddenError("Пользователь заблокирован")

        pair = self._issue_pair(user.id)
        self.repository.commit()
        return pair

    def logout(self, refresh_token: str) -> None:
        """Отзывает refresh-токен. Неизвестный или чужой токен игнорируется."""
        record = self.repository.get_refresh_token(hash_token(refresh_token))
        if record is not None:
            self.repository.revoke_refresh_token(record.id)
            self.repository.commit()

    def _issue_pair(self, user_id: int) -> TokenPair:
        """Выпускает access + refresh и запоминает хеш refresh-токена для отзыва."""
        refresh_token = create_refresh_token(user_id)
        self.repository.add_refresh_token(
            RefreshTokenRecord(
                id=None,
                user_id=user_id,
                token_hash=hash_token(refresh_token),
                expires_at=decode_token(refresh_token, REFRESH).expires_at,
            )
        )
        return TokenPair(access_token=create_access_token(user_id), refresh_token=refresh_token)
