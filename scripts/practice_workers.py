"""Run the outbox relay and each independent consumer on their own AMQP channel."""
import asyncio
from app.core.observability import configure

from app.events.handlers import BINDINGS
from app.events.worker import run


async def main():
    async with asyncio.TaskGroup() as tasks:
        for mode in ("relay", *BINDINGS):
            tasks.create_task(run(mode), name=mode)


if __name__ == "__main__":
    configure("sirius-events")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
