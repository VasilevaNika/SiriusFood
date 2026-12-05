"""
Модуль инициализации подключения к СУБД PostgreSQL.
Адрес базы берётся из настроек (.env), а не из кода.
"""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from app.core.config import settings

# SQL_ECHO=1 — печатать в терминал все SQL-запросы (INSERT, UPDATE и т. д.).
engine = create_engine(settings.DATABASE_URL, echo=os.getenv("SQL_ECHO", "0") == "1")
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Генератор сессии базы данных для использования в Depends."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
