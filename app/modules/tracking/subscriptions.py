"""One Redis subscriber per FastAPI process, with local fan-out to sockets."""
import asyncio
import logging
from collections import defaultdict
from contextlib import contextmanager

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.order_events import CHANNEL

logger = logging.getLogger(__name__)


class OrderSubscriptions:
    def __init__(self, url):
        self.redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=1)
        self.listeners = defaultdict(set)

    @contextmanager
    def subscribe(self, order_id):
        queue = asyncio.Queue(maxsize=1)
        self.listeners[order_id].add(queue)
        try:
            yield queue
        finally:
            self.listeners[order_id].discard(queue)
            if not self.listeners[order_id]:
                del self.listeners[order_id]

    async def run(self):
        try:
            while True:
                try:
                    async with self.redis.pubsub() as subscriber:
                        await subscriber.subscribe(CHANNEL)
                        # Refresh connections after Redis reconnects.
                        for listeners in self.listeners.values():
                            for queue in listeners:
                                if queue.empty():
                                    queue.put_nowait(None)
                        async for packet in subscriber.listen():
                            if packet["type"] != "message":
                                continue
                            try:
                                raw_id, raw_time = packet["data"].split(":", 1)
                                order_id, timestamp = int(raw_id), float(raw_time)
                            except (TypeError, ValueError, AttributeError):
                                continue
                            for queue in self.listeners.get(order_id, ()):
                                if queue.empty():
                                    queue.put_nowait(timestamp)
                except (RedisError, OSError):
                    logger.warning("Redis order subscription unavailable, reconnecting")
                    await asyncio.sleep(2)
        finally:
            await self.redis.aclose()
