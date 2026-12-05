"""Redis signals only identify the order. Each client reads its current state from SQL."""
import logging
from time import time

from redis.exceptions import RedisError

from app.core.redis import redis_client

CHANNEL = "order_updates"
logger = logging.getLogger(__name__)


def signal(order_id: int) -> str:
    return f"{order_id}:{time():.6f}"


def publish_order(order_id: int) -> None:
    try:
        redis_client.publish(CHANNEL, signal(order_id))
    except RedisError:
        logger.warning("Could not publish order update %s", order_id, exc_info=True)
