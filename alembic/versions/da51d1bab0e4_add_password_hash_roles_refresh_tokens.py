"""add password_hash, roles, refresh_tokens

Revision ID: da51d1bab0e4
Revises: 2164295f338c
Create Date: 2026-10-21 01:27:51.719921

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'da51d1bab0e4'
down_revision: Union[str, None] = '2164295f338c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Заглушка вместо хеша для пользователей, созданных до появления паролей.
# Это не bcrypt-хеш, поэтому verify_password() для неё всегда вернёт False:
# такие пользователи не смогут войти, пока администратор не задаст пароль
# (python -m app.cli set-password <email>).
LOCKED_PASSWORD_HASH = "!"

ROLES = ("student", "cook", "courier", "admin")


def upgrade() -> None:
    # Таблица ролей и её заполнение.
    op.create_table(
        "roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=50), nullable=False, unique=True),
    )
    roles_table = sa.table("roles", sa.column("name", sa.String))
    op.bulk_insert(roles_table, [{"name": name} for name in ROLES])

    # Новые колонки users. Сначала nullable=True — в таблице уже есть пользователи.
    op.add_column("users", sa.Column("password_hash", sa.String(), nullable=True))
    op.add_column("users", sa.Column("role_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_users_role_id", "users", "roles", ["role_id"], ["id"])

    # Всем существующим пользователям — роль student и «закрытый» пароль.
    op.execute("UPDATE users SET role_id = (SELECT id FROM roles WHERE name = 'student')")
    op.execute(f"UPDATE users SET password_hash = '{LOCKED_PASSWORD_HASH}'")

    # Теперь пустых значений нет — делаем колонки обязательными.
    op.alter_column("users", "role_id", nullable=False)
    op.alter_column("users", "password_hash", nullable=False)

    # Выданные refresh-токены (храним только SHA-256 от токена).
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("is_revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(op.f("ix_refresh_tokens_user_id"), "refresh_tokens", ["user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_refresh_tokens_user_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_constraint("fk_users_role_id", "users", type_="foreignkey")
    op.drop_column("users", "role_id")
    op.drop_column("users", "password_hash")
    op.drop_table("roles")
