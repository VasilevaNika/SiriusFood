"""
Отслеживание доставки в реальном времени — клиент Server Streaming (ЛР № 6, 9 баллов).

Монолит подписывается на поток TrackDelivery микросервиса и печатает статусы по
мере их прихода. Один запрос — много ответов: соединение остаётся открытым, пока
доставка не завершится, опрашивать сервер каждые N секунд не нужно.

    python -m scripts.track_delivery 3              # ждать реальных изменений
                                                    # (курьер жмёт «выехал» / «доставил» в Swagger)
    python -m scripts.track_delivery 3 --simulate   # сервис сам ведёт курьера:
                                                    # in_progress -> on_the_way -> completed, шаг 2 с

Нужно: запущенный микросервис (python -m delivery_service) и существующая доставка.
"""
import argparse
import asyncio
import sys
from datetime import timezone

from app.core.config import settings
from app.entities.errors import DomainError
from app.modules.delivery.grpc_client import GrpcDeliveryGateway

ICONS = {"in_progress": "📦", "on_the_way": "🛵", "completed": "✅", "cancelled": "❌", "pending": "⏳"}


async def track(delivery_id: int, simulate: bool, target: str) -> None:
    gateway = GrpcDeliveryGateway(target)
    print(f"Подписка на доставку #{delivery_id} ({target}){' — демо-режим' if simulate else ''}. Ctrl+C — выход")
    try:
        async for update in gateway.track(delivery_id, simulate=simulate):
            at = update.changed_at.replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")
            print(f"[{at}] {ICONS.get(update.status, '•')} {update.status:<12} {update.description}", flush=True)
        print("Доставка завершена, сервер закрыл поток.")
    finally:
        await gateway.close()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m scripts.track_delivery")
    parser.add_argument("delivery_id", type=int)
    parser.add_argument("--simulate", action="store_true", help="сервис сам проводит доставку по шагам")
    parser.add_argument("--target", default=settings.DELIVERY_GRPC_TARGET)
    args = parser.parse_args()
    try:
        asyncio.run(track(args.delivery_id, args.simulate, args.target))
    except DomainError as error:
        sys.exit(f"Ошибка: {error.message}")
    except KeyboardInterrupt:
        print("\nОтписались от доставки.")


if __name__ == "__main__":
    main()
