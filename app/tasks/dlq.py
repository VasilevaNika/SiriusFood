"""
Разбор Dead Letter Queue вручную.

    python -m app.tasks.dlq list       # что лежит в dlq и почему упало
    python -m app.tasks.dlq requeue    # вернуть все задачи в рабочую очередь (сервис починили)
    python -m app.tasks.dlq purge      # выбросить все «мёртвые» задачи

Очередь dlq в Redis — это обычный список (LIST) с именем "dlq"; каждый элемент —
сообщение Celery в JSON. То же самое можно посмотреть «сырым»:
    redis-cli LRANGE dlq 0 -1
"""
import argparse
import base64
import json
from dataclasses import dataclass

from redis import Redis

from app.core import redis as redis_module
from app.core.celery_app import DEAD_LETTER_QUEUE, DEFAULT_QUEUE, celery_app


@dataclass
class DeadLetter:
    task: str
    args: list
    kwargs: dict
    reason: str
    failed_at: str
    retries: int
    original_task_id: str


def parse_message(raw: str) -> DeadLetter:
    """Разбирает сообщение Celery (protocol 2), как его хранит транспорт Redis."""
    message = json.loads(raw)
    headers = message.get("headers", {})
    body = json.loads(base64.b64decode(message["body"]))
    args, kwargs = body[0], body[1]
    return DeadLetter(
        task=headers.get("task", "?"),
        args=args,
        kwargs=kwargs,
        reason=headers.get("x-dead-letter-reason", "?"),
        failed_at=headers.get("x-failed-at", "?"),
        retries=headers.get("x-retries", 0),
        original_task_id=headers.get("x-original-task-id", "?"),
    )


def dead_letters(redis: Redis | None = None) -> list[DeadLetter]:
    redis = redis or redis_module.redis_client
    # LPUSH добавляет в начало, поэтому с конца — самые старые.
    return [parse_message(raw) for raw in reversed(redis.lrange(DEAD_LETTER_QUEUE, 0, -1))]


def requeue_all(redis: Redis | None = None) -> int:
    """Перекладывает задачи из dlq обратно в default (по одной, начиная со старых)."""
    redis = redis or redis_module.redis_client
    moved = 0
    while (raw := redis.rpop(DEAD_LETTER_QUEUE)) is not None:
        letter = parse_message(raw)
        celery_app.send_task(letter.task, args=letter.args, kwargs=letter.kwargs, queue=DEFAULT_QUEUE)
        moved += 1
    return moved


def purge(redis: Redis | None = None) -> int:
    redis = redis or redis_module.redis_client
    count = redis.llen(DEAD_LETTER_QUEUE)
    redis.delete(DEAD_LETTER_QUEUE)
    return count


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.tasks.dlq")
    parser.add_argument("command", choices=["list", "requeue", "purge"])
    args = parser.parse_args(argv)

    if args.command == "list":
        letters = dead_letters()
        print(f"В Dead Letter Queue задач: {len(letters)}")
        for letter in letters:
            print(f"  {letter.failed_at}  {letter.task}{tuple(letter.args)}  "
                  f"после {letter.retries} повторов: {letter.reason}")
    elif args.command == "requeue":
        print(f"Возвращено в очередь {DEFAULT_QUEUE}: {requeue_all()}")
    else:
        print(f"Удалено из Dead Letter Queue: {purge()}")


if __name__ == "__main__":
    main()
