"""
Консольная утилита администратора.

Работает с теми же UserService и репозиторием, что и HTTP-API, — пример того,
что бизнес-логика не привязана к FastAPI.

    python -m app.cli create-user admin@sirius.ru --role admin
    python -m app.cli set-password old1@sirius.ru

Пароль запрашивается интерактивно и не попадает в историю команд.
"""
import argparse
import getpass
import sys

from app.database import SessionLocal
from app.entities import Role
from app.entities.errors import DomainError
from app.modules.users.repository import SqlUserRepository
from app.modules.users.service import UserService
from app.schemas import MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH


def ask_password() -> str:
    password = getpass.getpass("Пароль: ")
    if password != getpass.getpass("Повторите пароль: "):
        sys.exit("Пароли не совпадают")
    if len(password) < MIN_PASSWORD_LENGTH or len(password.encode()) > MAX_PASSWORD_BYTES:
        sys.exit(f"Пароль: от {MIN_PASSWORD_LENGTH} символов и не длиннее {MAX_PASSWORD_BYTES} байт")
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-user", help="создать пользователя с любой ролью")
    create.add_argument("email")
    create.add_argument("--role", choices=Role.ALL, default=Role.STUDENT)

    reset = commands.add_parser("set-password", help="задать пароль существующему пользователю")
    reset.add_argument("email")

    args = parser.parse_args(argv)
    password = ask_password()

    with SessionLocal() as db:
        service = UserService(SqlUserRepository(db))
        try:
            if args.command == "create-user":
                user = service.register(args.email, password, role=args.role)
                print(f"Создан пользователь #{user.id} {user.email} с ролью {user.role}")
            else:
                service.set_password(args.email, password)
                print(f"Пароль пользователя {args.email} обновлён")
        except DomainError as error:
            sys.exit(error.message)


if __name__ == "__main__":
    main()
