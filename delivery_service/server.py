"""
Запуск микросервиса доставки — отдельный процесс, отдельный порт.

    python -m delivery_service                 # слушает DELIVERY_GRPC_LISTEN (по умолчанию 127.0.0.1:50051)
    python delivery_server.py                  # то же самое, как в методичке
    python -m delivery_service --listen 0.0.0.0:50051

Сервер асинхронный (grpc.aio): тысячи открытых потоков TrackDelivery и чатов
ждут событий в одном event loop и не занимают по потоку ОС каждый.

Безопасность: по умолчанию сервис слушает только 127.0.0.1 — он внутренний,
снаружи к нему обращается только монолит, который сам проверяет JWT и права.
Канал без TLS (insecure) допустим только внутри одной машины или закрытой сети.
"""
import argparse
import asyncio
import logging
import threading
from dataclasses import dataclass

import grpc

from app.core.config import settings
from delivery_contract import delivery_pb2_grpc as pb_grpc
from delivery_service.runtime import DeliveryRuntime
from delivery_service.servicer import DeliveryServicer

logger = logging.getLogger("delivery_service")


def build_server(
    listen: str, runtime: DeliveryRuntime, servicer: pb_grpc.DeliveryServiceServicer | None = None
) -> tuple[grpc.aio.Server, int]:
    """Создаёт сервер и возвращает его вместе с фактическим портом (для listen ':0' — случайный)."""
    server = grpc.aio.server()
    pb_grpc.add_DeliveryServiceServicer_to_server(servicer or DeliveryServicer(runtime), server)
    port = server.add_insecure_port(listen)
    if port == 0:
        raise RuntimeError(f"Не удалось занять адрес {listen}: порт занят?")
    return server, port


async def serve(listen: str) -> None:
    runtime = DeliveryRuntime()
    server, port = build_server(listen, runtime)
    await server.start()
    logger.info("Delivery gRPC Server running on %s (хранилище: %s)", listen, settings.STORAGE_BACKEND)
    try:
        await server.wait_for_termination()
    finally:
        # Плавная остановка: новые вызовы не принимаются, начатым даётся 3 секунды.
        await server.stop(grace=3)
        await runtime.close()


@dataclass
class RunningServer:
    """Сервер, запущенный в фоновом потоке (для тестов и демонстрационных скриптов)."""

    port: int
    _loop: asyncio.AbstractEventLoop
    _server: grpc.aio.Server
    _thread: threading.Thread

    @property
    def target(self) -> str:
        return f"127.0.0.1:{self.port}"

    def stop(self) -> None:
        asyncio.run_coroutine_threadsafe(self._server.stop(grace=None), self._loop).result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)


def start_in_thread(
    listen: str = "127.0.0.1:0",
    runtime: DeliveryRuntime | None = None,
    servicer: pb_grpc.DeliveryServiceServicer | None = None,
) -> RunningServer:
    """servicer — подменить реализацию (тесты медленного и «мигающего» сервиса)."""
    loop = asyncio.new_event_loop()
    started = threading.Event()
    box: dict = {}

    def run():
        asyncio.set_event_loop(loop)

        async def boot():
            server, port = build_server(listen, runtime or DeliveryRuntime(), servicer)
            await server.start()
            box.update(server=server, port=port)
            started.set()

        loop.run_until_complete(boot())
        loop.run_forever()
        loop.close()

    thread = threading.Thread(target=run, name="delivery-grpc", daemon=True)
    thread.start()
    if not started.wait(timeout=10):
        raise RuntimeError("gRPC-сервер не запустился за 10 секунд")
    return RunningServer(box["port"], loop, box["server"], thread)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m delivery_service")
    parser.add_argument("--listen", default=settings.DELIVERY_GRPC_LISTEN)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(serve(args.listen))
    except KeyboardInterrupt:
        logger.info("Delivery gRPC Server остановлен")
