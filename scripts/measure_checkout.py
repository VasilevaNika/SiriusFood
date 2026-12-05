"""
Замер POST /orders/create «до / после» Celery (ЛР № 5).

Режимы:
    sync   — BACKGROUND_JOBS=sync: PDF (2 с), email (1 с) и SMS (1 с) выполняются в запросе;
    celery — BACKGROUND_JOBS=celery: запрос только ставит три задачи в очередь, работает воркер.

Для каждого режима скрипт запускает uvicorn (и воркер Celery), входит студентом,
оформляет N заказов подряд и меряет время ответа API. В режиме celery дополнительно
меряет, через сколько после ответа все три задачи заказа действительно выполнены.

    python -m scripts.measure_checkout            # по 20 заказов в каждом режиме
    python -m scripts.measure_checkout --orders 5

Нужно: docker compose up -d db redis, alembic upgrade head, хотя бы одно блюдо в меню.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from redis import Redis  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.modules.users.repository import SqlUserRepository  # noqa: E402
from app.modules.users.service import UserService  # noqa: E402
from app.tasks.idempotency import DONE, idempotency_key  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "loadtest" / "lr5"
DOCS = ROOT / "docs" / "lr5"
EMAIL, PASSWORD = "bench@sirius.ru", "bench-password-1"


def prepare_student() -> None:
    with SessionLocal() as db:
        service = UserService(SqlUserRepository(db))
        user = service.repository.get_by_email(EMAIL) or service.register(EMAIL, PASSWORD, "89990000001")
        service.repository.update_balance(user.id, 49_000)
        service.repository.commit()


def request(method: str, url: str, body: dict | None = None, token: str | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=30) as r:
        return json.loads(r.read())


def wait_until(check, timeout: float, what: str) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return
        time.sleep(0.2)
    raise RuntimeError(f"Не дождались: {what}")


def server_up(host: str) -> bool:
    try:
        urllib.request.urlopen(f"{host}/menu/categories", timeout=1)
        return True
    except OSError:
        return False


def run_mode(mode: str, args) -> dict:
    print(f"\n=== BACKGROUND_JOBS={mode} ===")
    env = {**os.environ, "BACKGROUND_JOBS": mode, "FAKE_FAILURES": "false", "PYTHONIOENCODING": "utf-8"}
    host = f"http://127.0.0.1:{args.port}"
    processes = [subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.port),
         "--log-level", "warning", "--no-access-log"], cwd=ROOT, env=env)]
    worker_log = RESULTS / f"worker_{mode}.log"
    if mode == "celery":
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "app.core.celery_app", "worker", "-Q", "default",
             "-l", "info", "--pool=threads", "--concurrency=8", "-n", "bench@%h"],
            cwd=ROOT, env=env, stdout=open(worker_log, "w", encoding="utf-8"), stderr=subprocess.STDOUT))
    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        wait_until(lambda: server_up(host), 30, "запуск uvicorn")
        if mode == "celery":
            wait_until(lambda: "ready" in worker_log.read_text(encoding="utf-8"), 60, "запуск воркера")
        token = request("POST", f"{host}/auth/login", {"email": EMAIL, "password": PASSWORD})["access_token"]
        item_id = next(i["id"] for i in request("GET", f"{host}/menu/items") if i["is_available"])

        api_ms, done_ms = [], []
        for _ in range(args.orders):
            started = time.perf_counter()
            order_id = request("POST", f"{host}/orders/create", {"item_id": item_id, "quantity": 1}, token)["order_id"]
            api_ms.append((time.perf_counter() - started) * 1000)
            keys = [idempotency_key(op, order_id) for op in ("pdf", "email", "sms")]
            # Когда всё действительно сделано (в sync — уже к моменту ответа).
            wait_until(lambda: all(redis.get(k) == DONE for k in keys), 30, f"задачи заказа {order_id}")
            done_ms.append((time.perf_counter() - started) * 1000)
            print(f"  заказ #{order_id}: ответ API {api_ms[-1]:.0f} мс, всё готово через {done_ms[-1]:.0f} мс")
    finally:
        for process in processes:
            process.terminate()
            process.wait()

    def describe(values):
        ordered = sorted(values)
        return {"avg": round(statistics.mean(values)), "median": round(statistics.median(values)),
                "p95": round(ordered[int(len(ordered) * 0.95) - 1]), "min": round(min(values)),
                "max": round(max(values))}

    return {"api_ms": describe(api_ms), "done_ms": describe(done_ms), "raw_api_ms": [round(v) for v in api_ms]}


def plot(summary: dict) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    sync, celery = summary["sync"], summary["celery"]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    labels = ["До (синхронно)", "После (Celery)"]
    colors = ["#c0504d", "#4f81bd"]
    bars = axes[0].bar(labels, [sync["api_ms"]["avg"], celery["api_ms"]["avg"]], color=colors)
    axes[0].bar_label(bars, labels=[f"{sync['api_ms']['avg']} мс", f"{celery['api_ms']['avg']} мс"])
    axes[0].set_title("Среднее время ответа POST /orders/create")
    axes[0].margins(y=0.15)
    axes[1].plot(range(1, len(sync["raw_api_ms"]) + 1), sync["raw_api_ms"], "o-", color=colors[0], label=labels[0])
    axes[1].plot(range(1, len(celery["raw_api_ms"]) + 1), celery["raw_api_ms"], "o-", color=colors[1], label=labels[1])
    axes[1].set_yscale("log")
    axes[1].set_xlabel("номер заказа")
    axes[1].set_ylabel("мс (логарифмическая шкала)")
    axes[1].set_title("Время ответа каждого заказа")
    axes[1].legend()
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(DOCS / "checkout_latency.png", dpi=110)

    s, c = sync["api_ms"], celery["api_ms"]
    rows = [
        ("Среднее время ответа API, мс", s["avg"], c["avg"], f"в {s['avg'] / c['avg']:.0f} раз меньше"),
        ("Медиана, мс", s["median"], c["median"], f"в {s['median'] / c['median']:.0f} раз меньше"),
        ("95-й перцентиль, мс", s["p95"], c["p95"], ""),
        ("Минимум / максимум, мс", f"{s['min']} / {s['max']}", f"{c['min']} / {c['max']}", ""),
        ("Чек, письмо и SMS готовы через (среднее), мс", sync["done_ms"]["avg"], celery["done_ms"]["avg"],
         "задачи идут параллельно"),
    ]
    table = ["| Метрика | До (синхронно) | После (Celery) | Изменение |", "|---|---|---|---|"]
    table += [f"| {a} | {b} | {c_} | {d} |" for a, b, c_, d in rows]
    (DOCS / "results.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    print("\n".join(table))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=20)
    parser.add_argument("--port", type=int, default=8030)
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    prepare_student()
    summary = {"orders": args.orders}
    for mode in ("sync", "celery"):
        summary[mode] = run_mode(mode, args)
    (RESULTS / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    plot(summary)


if __name__ == "__main__":
    main()
