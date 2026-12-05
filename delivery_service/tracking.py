"""
Рассылка изменений статуса доставки подписчикам TrackDelivery (server streaming).

Каждый открытый поток TrackDelivery подписывается на свою доставку и получает
очередь asyncio.Queue. Когда логика меняет статус (назначен, выехал, доставлен),
она вызывает StatusHub.publish — и новый статус кладётся в очереди всех подписчиков.

Изменение может прийти из другого потока (например, gRPC-вызов CompleteDelivery
обрабатывается одновременно с открытым TrackDelivery), а asyncio.Queue не
потокобезопасна. Поэтому вместе с очередью запоминается её event loop, и
значение кладётся через loop.call_soon_threadsafe.

Хаб живёт в памяти одного процесса микросервиса. Если запустить несколько
экземпляров сервиса, вместо него нужен общий брокер (например, Redis Pub/Sub).
"""
import asyncio
import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from copy import copy

from app.entities import Delivery


class StatusHub:

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(list)

    @contextmanager
    def subscribe(self, delivery_id: int) -> Iterator[asyncio.Queue]:
        """Подписка на изменения одной доставки; отписка — при выходе из with."""
        entry = (asyncio.get_running_loop(), asyncio.Queue())
        with self._lock:
            self._subscribers[delivery_id].append(entry)
        try:
            yield entry[1]
        finally:
            with self._lock:
                self._subscribers[delivery_id].remove(entry)
                if not self._subscribers[delivery_id]:
                    del self._subscribers[delivery_id]

    def publish(self, delivery: Delivery) -> None:
        with self._lock:
            targets = list(self._subscribers.get(delivery.id, ()))
        for loop, queue in targets:
            if not loop.is_closed():
                loop.call_soon_threadsafe(queue.put_nowait, copy(delivery))

    def subscribers(self, delivery_id: int) -> int:
        with self._lock:
            return len(self._subscribers.get(delivery_id, ()))
