"""Сборка слоёв модуля auth для FastAPI (Depends)."""
from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import uses_memory_storage
from app.core.memory_db import memory_db
from app.database import get_db
from app.modules.auth.repository import AuthRepository, MemoryAuthRepository, SqlAuthRepository
from app.modules.auth.service import AuthService


def get_auth_repository(db: Session = Depends(get_db)) -> AuthRepository:
    if uses_memory_storage():
        return MemoryAuthRepository(memory_db)
    return SqlAuthRepository(db)


def get_auth_service(repository: AuthRepository = Depends(get_auth_repository)) -> AuthService:
    return AuthService(repository)
