"""Сборка слоёв модуля users для FastAPI (Depends)."""
from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import uses_memory_storage
from app.core.memory_db import memory_db
from app.database import get_db
from app.modules.users.repository import (
    MemoryUserRepository,
    SqlUserRepository,
    UserRepository,
)
from app.modules.users.service import UserService


def get_user_repository(db: Session = Depends(get_db)) -> UserRepository:
    if uses_memory_storage():
        return MemoryUserRepository(memory_db)
    return SqlUserRepository(db)


def get_user_service(
    repository: UserRepository = Depends(get_user_repository),
) -> UserService:
    return UserService(repository)
