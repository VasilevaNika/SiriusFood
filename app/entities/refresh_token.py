"""Запись о выданном refresh-токене."""
from dataclasses import dataclass
from datetime import datetime


@dataclass
class RefreshTokenRecord:
    id: int | None
    user_id: int
    token_hash: str  # SHA-256 от токена; сам токен не хранится
    expires_at: datetime
    is_revoked: bool = False
