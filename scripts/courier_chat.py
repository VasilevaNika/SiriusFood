"""
Чат покупателя и курьера — клиент Bidirectional Streaming (ЛР № 6, 10 баллов).

Запустите в двух терминалах — за покупателя и за курьера одной доставки:

    python -m scripts.courier_chat 3 --email student@sirius.ru
    python -m scripts.courier_chat 3 --email courier@sirius.ru

Пароль спрашивается и проверяется монолитом (его база пользователей); в
микросервис уходит только id пользователя, а сервис сам проверяет, что это
курьер или владелец заказа этой доставки. Посторонний получит отказ.

В одном gRPC-вызове два независимых потока: мы пишем, когда хотим, а сообщения
собеседника приходят сразу, без запроса с нашей стороны.
Команды: /exit — выйти (или Ctrl+C).
"""
import argparse
import asyncio
import getpass
import sys
import threading
from datetime import timezone

from app.core.config import settings
from app.core.security import verify_password
from app.database import SessionLocal
from app.entities.errors import DomainError
from app.modules.delivery.grpc_client import ChatSession, GrpcDeliveryGateway
from app.modules.users.repository import SqlUserRepository

TITLES = {"customer": "Покупатель", "courier": "Курьер", "system": "Сервис"}


def authenticate(email: str) -> int:
    password = getpass.getpass(f"Пароль для {email}: ")
    with SessionLocal() as db:
        user = SqlUserRepository(db).get_by_email(email)
    if user is None or not verify_password(password, user.password_hash):
        sys.exit("Неверный email или пароль")
    return user.id


async def print_incoming(chat: ChatSession, me: int) -> None:
    async for entry in chat:
        at = entry.sent_at.replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M")
        who = "Вы" if entry.sender_id == me else TITLES.get(entry.sender_role, entry.sender_role)
        print(f"\r[{at}] {who}: {entry.text}\n> ", end="", flush=True)


def keyboard_lines() -> asyncio.Queue:
    """
    Строки с клавиатуры. input() блокирует, поэтому читаем в отдельном потоке-демоне
    (он не помешает выйти из программы), а строки передаём в event loop через очередь —
    приём сообщений собеседника в это время продолжается.
    """
    loop, lines = asyncio.get_running_loop(), asyncio.Queue()

    def read():
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, None)  # конец ввода (Ctrl+Z / Ctrl+D)

    threading.Thread(target=read, daemon=True).start()
    return lines


async def chat(delivery_id: int, user_id: int, target: str) -> None:
    gateway = GrpcDeliveryGateway(target)
    session = await gateway.open_chat(delivery_id, user_id)
    incoming = asyncio.create_task(print_incoming(session, user_id))
    print(f"Чат доставки #{delivery_id}. Пишите сообщение и Enter, /exit — выход.\n> ", end="", flush=True)
    lines = keyboard_lines()
    try:
        while not incoming.done():
            reader = asyncio.create_task(lines.get())
            done, _ = await asyncio.wait({reader, incoming}, return_when=asyncio.FIRST_COMPLETED)
            if incoming in done:
                reader.cancel()
                break
            line = reader.result()
            text = (line or "").strip()
            if line is None or text == "/exit":
                break
            if text:
                await session.send(text)
                print("> ", end="", flush=True)
        if incoming.done() and incoming.exception():
            raise incoming.exception()
    finally:
        session.cancel()
        incoming.cancel()
        await gateway.close()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m scripts.courier_chat")
    parser.add_argument("delivery_id", type=int)
    parser.add_argument("--email", required=True)
    parser.add_argument("--target", default=settings.DELIVERY_GRPC_TARGET)
    args = parser.parse_args()
    user_id = authenticate(args.email)
    try:
        asyncio.run(chat(args.delivery_id, user_id, args.target))
        print("\nВы вышли из чата.")
    except DomainError as error:
        sys.exit(f"\nОшибка: {error.message}")
    except KeyboardInterrupt:
        print("\nВы вышли из чата.")


if __name__ == "__main__":
    main()
