"""
Автоматический замер «до / после» внедрения кеша (ЛР № 4).

Для каждого режима (cache off / cache on):
  1. запускает приложение (uvicorn, 1 процесс) с CACHE_ENABLED=false или true;
  2. сбрасывает ключи menu:* в Redis, чтобы все замеры начинались одинаково;
  3. запоминает счётчики PostgreSQL (pg_stat_database) и раз в 2 секунды
     снимает загрузку CPU контейнера с базой (docker stats) — аналог Load Average;
  4. делает 200 последовательных запросов одним клиентом — «чистое» время
     ответа без очереди (без кеша каждый запрос — miss, с кешем — hit);
  5. запускает Locust без веб-интерфейса: 500 пользователей, 50 в секунду, 60 секунд;
  6. сохраняет CSV Locust и итог в loadtest/results/summary.json.

    python -m scripts.loadtest                 # оба режима
    python -m scripts.loadtest --users 100 --out results_100   # второй сценарий
    python -m scripts.plot_results             # графики в docs/lr4/

Нужно: docker compose up -d db redis, alembic upgrade head, python -m scripts.seed_menu.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import psycopg2
from redis import Redis

from app.core.config import settings

ROOT = Path(__file__).resolve().parent.parent
RESULTS_ROOT = ROOT / "loadtest"
RESULTS = RESULTS_ROOT / "results"
DB_CONTAINER = "sirius_food_lab-db-1"


def pg_counters() -> dict[str, int]:
    """Сколько транзакций и прочитанных строк насчитал PostgreSQL с момента запуска."""
    with psycopg2.connect(settings.DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT xact_commit + xact_rollback, tup_returned, tup_fetched "
            "FROM pg_stat_database WHERE datname = current_database()"
        )
        transactions, returned, fetched = cur.fetchone()
    return {"transactions": transactions, "rows_returned": returned, "rows_fetched": fetched}


class CpuSampler(threading.Thread):
    """Раз в 2 секунды спрашивает у Docker загрузку CPU контейнера PostgreSQL."""

    def __init__(self):
        super().__init__(daemon=True)
        self.samples: list[float] = []
        self.stopped = threading.Event()

    def run(self):
        while not self.stopped.is_set():
            out = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}", DB_CONTAINER],
                capture_output=True, text=True,
            ).stdout.strip().rstrip("%")
            try:
                self.samples.append(float(out))
            except ValueError:
                pass
            self.stopped.wait(2)


def wait_until_up(url: str, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"Приложение не ответило на {url}")


def single_client_latency(url: str, count: int) -> dict[str, float]:
    """Время ответа одного клиента без конкурентов, мс."""
    urllib.request.urlopen(url).read()  # первый запрос заполняет кеш (в режиме с кешем)
    timings = []
    for _ in range(count):
        started = time.perf_counter()
        urllib.request.urlopen(url).read()
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    return {
        "avg_ms": round(statistics.mean(timings), 1),
        "p50_ms": round(timings[len(timings) // 2], 1),
        "p95_ms": round(timings[int(len(timings) * 0.95)], 1),
    }


def run_mode(name: str, cache: bool, args) -> dict:
    print(f"\n=== {name}: CACHE_ENABLED={cache} ===")
    env = {**os.environ, "CACHE_ENABLED": str(cache).lower(), "CACHE_WARMUP": "false"}
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(args.port), "--log-level", "warning", "--no-access-log"],
        cwd=ROOT, env=env,
    )
    host = f"http://127.0.0.1:{args.port}"
    try:
        wait_until_up(f"{host}/menu/categories")
        redis = Redis.from_url(settings.REDIS_URL)
        for key in redis.scan_iter("menu:*"):
            redis.delete(key)

        single = single_client_latency(f"{host}/menu/items", args.sequential)
        print(f"Один клиент, {args.sequential} запросов: {single}")

        before = pg_counters()
        sampler = CpuSampler()
        sampler.start()
        started = time.time()
        subprocess.run(
            [sys.executable, "-m", "locust", "-f", "locustfile.py", "--headless",
             "-u", str(args.users), "-r", str(args.spawn_rate), "-t", args.duration,
             "--host", host, "--tags", *args.tags, "--csv", str(RESULTS / name),
             "--only-summary", "--loglevel", "WARNING"],
            cwd=ROOT, check=False,
        )
        elapsed = time.time() - started
        sampler.stopped.set()
        sampler.join()
        after = pg_counters()
    finally:
        server.terminate()
        server.wait()

    db = {key: after[key] - before[key] for key in before}
    return {
        "cache": cache,
        "single_client": single,
        "seconds": round(elapsed, 1),
        "db_transactions": db["transactions"],
        "db_transactions_per_sec": round(db["transactions"] / elapsed, 1),
        "db_rows_returned": db["rows_returned"],
        "db_cpu_avg_percent": round(statistics.mean(sampler.samples), 1) if sampler.samples else None,
        "db_cpu_max_percent": max(sampler.samples, default=None),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=500)
    parser.add_argument("--spawn-rate", type=int, default=50)
    parser.add_argument("--duration", default="60s")
    parser.add_argument("--port", type=int, default=8020)
    parser.add_argument("--sequential", type=int, default=200)
    parser.add_argument("--tags", nargs="+", default=["menu"])
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--out", default="results", help="папка внутри loadtest/ для результатов")
    args = parser.parse_args()

    global RESULTS
    RESULTS = RESULTS_ROOT / args.out

    RESULTS.mkdir(parents=True, exist_ok=True)
    summary_path = RESULTS / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    summary["params"] = {"users": args.users, "spawn_rate": args.spawn_rate,
                         "duration": args.duration, "tags": args.tags}
    modes = {"before": False, "after": True}
    for name, cache in modes.items():
        if args.only in (None, name):
            summary[name] = run_mode(name, cache, args)
            # пауза, чтобы PostgreSQL «остыл» перед следующим замером
            time.sleep(10)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
