"""JWT-protected WebSocket and a standalone demo page."""
import asyncio
from contextlib import suppress
from pathlib import Path
from time import monotonic

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.core.jwt import ACCESS, decode_token
from app.entities.errors import ForbiddenError, UnauthorizedError
from app.modules.tracking.repository import read_order
from app.modules.tracking.service import snapshot

router = APIRouter()
HEARTBEAT_SECONDS = 15
PONG_TIMEOUT = 8


@router.get("/tracking", include_in_schema=False)
def demo():
    return FileResponse(Path(__file__).with_name("demo.html"), media_type="text/html")


@router.websocket("/ws/orders/{order_id}")
async def track_order(ws: WebSocket, order_id: int):
    await ws.accept()
    try:
        auth = await asyncio.wait_for(ws.receive_json(), timeout=5)
        token = auth["token"]
        if not isinstance(token, str):
            raise ValueError("Expected an access token")
        claims = decode_token(token, ACCESS)
    except WebSocketDisconnect:
        return
    except (UnauthorizedError, KeyError, TypeError, ValueError, TimeoutError):
        await ws.close(4401)
        return

    async def current(timestamp=None):
        decode_token(token, ACCESS)
        state = await run_in_threadpool(snapshot, read_order, order_id, claims.user_id)
        if timestamp is not None:
            state["published_at"] = timestamp
        return state

    subscriptions = ws.app.state.order_subscriptions
    try:
        with subscriptions.subscribe(order_id) as updates:
            previous = await current()
            await ws.send_json(previous)
            receive = asyncio.create_task(ws.receive_json())
            update = asyncio.create_task(updates.get())
            next_ping = monotonic() + HEARTBEAT_SECONDS
            pong_deadline = None
            try:
                while True:
                    deadline = min(next_ping, pong_deadline) if pong_deadline is not None else next_ping
                    ready, _ = await asyncio.wait(
                        (receive, update), timeout=max(0, deadline - monotonic()),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if receive in ready:
                        message = receive.result()
                        if isinstance(message, dict) and message.get("type") == "pong":
                            pong_deadline = None
                        receive = asyncio.create_task(ws.receive_json())

                    now = monotonic()
                    if pong_deadline is not None and now >= pong_deadline:
                        await ws.close(4408)
                        return
                    heartbeat = now >= next_ping
                    if heartbeat:
                        await ws.send_json({"type": "ping"})
                        pong_deadline = now + PONG_TIMEOUT
                        next_ping = now + HEARTBEAT_SECONDS

                    if update in ready or heartbeat:
                        timestamp = update.result() if update in ready else None
                        if update in ready:
                            update = asyncio.create_task(updates.get())
                        state = await current(timestamp)
                        if (state["order_status"], state["delivery_status"]) != (
                            previous["order_status"], previous["delivery_status"]
                        ):
                            await ws.send_json(state)
                            previous = state
            finally:
                for task in (receive, update):
                    task.cancel()
                await asyncio.gather(receive, update, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    except UnauthorizedError:
        with suppress(RuntimeError):
            await ws.close(4401)
    except ForbiddenError:
        with suppress(RuntimeError):
            await ws.close(4403)
    except ValueError:
        with suppress(RuntimeError):
            await ws.close(4400)
