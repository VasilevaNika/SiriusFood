"""Local load checks for a single-use promo and concurrent tracking sockets."""
import argparse
import asyncio
import json
import statistics
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from time import perf_counter, time
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect

from app import models
from app.core.jwt import create_access_token
from app.database import SessionLocal


def seed(mode):
    suffix = uuid4().hex[:12]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal.begin() as db:
        roles = {row.name: row.id for row in db.query(models.Role).all()}
        student = models.User(email=f"bench-student-{suffix}@example.org", role_id=roles["student"],
                              password_hash="!", balance=2000, is_blocked=False)
        cook = models.User(email=f"bench-cook-{suffix}@example.org", role_id=roles["cook"],
                           password_hash="!", balance=0, is_blocked=False)
        item = models.MenuItem(name=f"Практика {suffix}", price=100, is_available=True)
        promo = models.PromoCode(code=f"ONCE-{suffix.upper()}", discount_type="percent",
                                 discount_value=10, valid_from=now, valid_until=now + timedelta(hours=2),
                                 max_uses=1, min_order_amount=0, current_uses=0, is_active=True)
        students = [student]
        if mode == "promo":
            students.extend(models.User(
                email=f"bench-student-{suffix}-{index}@example.org", role_id=roles["student"],
                password_hash="!", balance=2000, is_blocked=False,
            ) for index in range(1, 32))
        db.add_all([*students, cook, item, promo])
        if mode == "tracking":
            db.add(models.User(email=f"bench-courier-{suffix}@example.org", role_id=roles["courier"],
                               password_hash="!", balance=0, is_blocked=False))
        db.flush()
        return item.id, promo.code, [create_access_token(user.id) for user in students], create_access_token(cook.id)


def memory():
    cid = subprocess.check_output(["docker", "compose", "ps", "-q", "api"], text=True).strip()
    if not cid:
        return "unavailable"
    return subprocess.check_output([
        "docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", cid,
    ], text=True).split("/")[0].strip()


async def promos(client, item, code, students, count):
    async def order(student):
        try:
            response = await client.post("/orders/create", json={"item_id": item, "quantity": 1, "promo_code": code},
                                         headers={"Authorization": f"Bearer {student}"})
            if response.status_code == 400 and "исчерпан" in response.text:
                return "promo exhausted"
            return str(response.status_code)
        except httpx.HTTPError as exc:
            return type(exc).__name__

    start = perf_counter()
    results = Counter(await asyncio.gather(*(order(students[index % len(students)]) for index in range(count))))
    print(json.dumps({"requests": count, "responses": dict(results), "seconds": round(perf_counter() - start, 2)}))
    assert results["200"] == 1 and results["promo exhausted"] == count - 1, results


async def tracking(client, item, student, cook, count, base, secondary):
    response = await client.post("/orders/create", json={"item_id": item, "quantity": 1},
                                 headers={"Authorization": f"Bearer {student}"})
    response.raise_for_status()
    order = response.json()["order_id"]
    baseline = await asyncio.to_thread(memory)
    connected = asyncio.Queue()

    async def follow(index):
        host = secondary if secondary and index % 2 else base
        url = host.replace("http://", "ws://").replace("https://", "wss://")
        async with connect(f"{url}/ws/orders/{order}", open_timeout=20) as ws:
            await ws.send(json.dumps({"token": student}))
            assert json.loads(await asyncio.wait_for(ws.recv(), 20))["order_status"] == "processing"
            connected.put_nowait(True)
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), 25))
                if message["type"] == "ping":
                    await ws.send(json.dumps({"type": "pong"}))
                if message.get("order_status") == "paid" and message.get("published_at"):
                    return 1000 * (time() - message["published_at"])

    async with asyncio.TaskGroup() as group:
        clients = [group.create_task(follow(index)) for index in range(count)]
        for _ in clients:
            await asyncio.wait_for(connected.get(), 30)
        peak = await asyncio.to_thread(memory)
        response = await client.post(f"/kitchen/orders/{order}/confirm", headers={"Authorization": f"Bearer {cook}"})
        response.raise_for_status()
    latencies = sorted(task.result() for task in clients)
    print(json.dumps({
        "sockets": count, "replicas": 2 if secondary else 1,
        "p50_ms": round(statistics.median(latencies), 2),
        "p95_ms": round(latencies[(95 * count + 99) // 100 - 1], 2),
        "max_ms": round(max(latencies), 2), "api_memory_idle": baseline, "api_memory_connected": peak,
    }))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("promo", "tracking"))
    parser.add_argument("--api", default="http://127.0.0.1:8010")
    parser.add_argument("--second-api")
    parser.add_argument("--count", type=int)
    args = parser.parse_args()
    count = args.count or (1000 if args.mode == "promo" else 100)
    if count < 1:
        parser.error("--count must be positive")
    item, code, students, cook = seed(args.mode)
    async with httpx.AsyncClient(
        base_url=args.api, timeout=120, limits=httpx.Limits(max_connections=count),
    ) as client:
        if args.mode == "promo":
            await promos(client, item, code, students, count)
        else:
            await tracking(client, item, students[0], cook, count, args.api, args.second_api)


if __name__ == "__main__":
    asyncio.run(main())
