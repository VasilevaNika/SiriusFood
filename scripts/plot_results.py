"""
Графики «до / после» по результатам scripts.loadtest (ЛР № 4).

    python -m scripts.plot_results

Читает loadtest/results/{before,after}_stats.csv, *_stats_history.csv и summary.json,
сохраняет PNG и таблицу в Markdown в docs/lr4/.
"""
import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "loadtest" / "results"
DOCS = ROOT / "docs" / "lr4"
SUFFIX = ""
ENDPOINT = "/menu/items"
COLORS = {"before": "#c0504d", "after": "#4f81bd"}
LABELS = {"before": "До (без кеша)", "after": "После (Redis Cache-Aside)"}


def read_stats(mode: str) -> dict[str, float]:
    with open(RESULTS / f"{mode}_stats.csv", encoding="utf-8") as file:
        row = next(r for r in csv.DictReader(file) if r["Name"] == ENDPOINT)
    return {
        "requests": int(row["Request Count"]),
        "failures": int(row["Failure Count"]),
        "rps": float(row["Requests/s"]),
        "avg": float(row["Average Response Time"]),
        "p50": float(row["50%"]),
        "p95": float(row["95%"]),
        "p99": float(row["99%"]),
        "max": float(row["Max Response Time"]),
    }


def read_history(mode: str) -> tuple[list[float], list[float], list[float]]:
    seconds, rps, p95 = [], [], []
    with open(RESULTS / f"{mode}_stats_history.csv", encoding="utf-8") as file:
        rows = [r for r in csv.DictReader(file) if r["Name"] == "Aggregated"]
    start = int(rows[0]["Timestamp"])
    for row in rows:
        if row["95%"] in ("N/A", ""):
            continue
        seconds.append(int(row["Timestamp"]) - start)
        rps.append(float(row["Requests/s"]))
        p95.append(float(row["95%"]))
    return seconds, rps, p95


def bar_chart(ax, title, values: dict[str, float], unit: str) -> None:
    modes = list(values)
    bars = ax.bar([LABELS[m] for m in modes], [values[m] for m in modes],
                  color=[COLORS[m] for m in modes])
    ax.bar_label(bars, labels=[f"{values[m]:,.0f} {unit}".replace(",", " ") for m in modes])
    ax.set_title(title)
    ax.margins(y=0.15)


def change(before: float, after: float) -> str:
    if after == before:
        return "без изменений"
    if after < before:
        return f"в {before / after:.1f} раза меньше"
    return f"в {after / before:.1f} раза больше"


def main() -> None:
    global RESULTS, SUFFIX
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results")
    args = parser.parse_args()
    RESULTS = ROOT / "loadtest" / args.out
    SUFFIX = "" if args.out == "results" else "_" + args.out.removeprefix("results_")
    DOCS.mkdir(parents=True, exist_ok=True)
    summary = json.loads((RESULTS / "summary.json").read_text(encoding="utf-8"))
    stats = {mode: read_stats(mode) for mode in ("before", "after")}

    # 1. RPS и задержки
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    bar_chart(axes[0], "Пропускная способность, запросов/с (больше — лучше)",
              {m: s["rps"] for m, s in stats.items()}, "RPS")
    width = 0.38
    metrics = ["avg", "p50", "p95", "p99"]
    for shift, mode in ((-width / 2, "before"), (width / 2, "after")):
        bars = axes[1].bar([i + shift for i in range(len(metrics))],
                           [stats[mode][m] for m in metrics], width,
                           label=LABELS[mode], color=COLORS[mode])
        axes[1].bar_label(bars, fmt="%.0f", fontsize=8)
    axes[1].set_xticks(range(len(metrics)), ["среднее", "медиана", "95-й перц.", "99-й перц."])
    axes[1].set_title("Время ответа GET /menu/items, мс (меньше — лучше)")
    axes[1].legend()
    fig.suptitle(f"{summary['params']['users']} пользователей, {summary['params']['duration']}")
    fig.tight_layout()
    fig.savefig(DOCS / f"rps_latency{SUFFIX}.png", dpi=110)

    # 2. Нагрузка на PostgreSQL
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    bar_chart(axes[0], "Запросов (транзакций) к PostgreSQL в секунду",
              {m: summary[m]["db_transactions_per_sec"] for m in stats}, "")
    bar_chart(axes[1], "Средняя загрузка CPU контейнера PostgreSQL, %",
              {m: summary[m]["db_cpu_avg_percent"] or 0 for m in stats}, "%")
    fig.tight_layout()
    fig.savefig(DOCS / f"database_load{SUFFIX}.png", dpi=110)

    # 3. Динамика во время теста
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    for mode in stats:
        seconds, rps, p95 = read_history(mode)
        axes[0].plot(seconds, rps, label=LABELS[mode], color=COLORS[mode])
        axes[1].plot(seconds, p95, label=LABELS[mode], color=COLORS[mode])
    axes[0].set_title("RPS по ходу теста")
    axes[1].set_title("95-й перцентиль по ходу теста, мс")
    for ax in axes:
        ax.set_xlabel("секунды от начала")
        ax.legend()
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(DOCS / f"timeline{SUFFIX}.png", dpi=110)

    # 4. Таблица для README
    b, a = stats["before"], stats["after"]
    sb, sa = summary["before"], summary["after"]

    def ratio(x, y):
        return f"× {x / y:.1f}" if y else "—"

    rows = [
        ("Запросов за тест", f"{b['requests']}", f"{a['requests']}", ratio(a["requests"], b["requests"])),
        ("RPS", f"{b['rps']:.0f}", f"{a['rps']:.0f}", ratio(a["rps"], b["rps"])),
        ("Среднее время ответа, мс", f"{b['avg']:.0f}", f"{a['avg']:.0f}", change(b['avg'], a['avg'])),
        ("Медиана, мс", f"{b['p50']:.0f}", f"{a['p50']:.0f}", change(b['p50'], a['p50'])),
        ("95-й перцентиль, мс", f"{b['p95']:.0f}", f"{a['p95']:.0f}", change(b['p95'], a['p95'])),
        ("99-й перцентиль, мс", f"{b['p99']:.0f}", f"{a['p99']:.0f}", change(b['p99'], a['p99'])),
        ("Ошибок (таймаут пула соединений → 500)", f"{b['failures']}", f"{a['failures']}", ""),
        ("Транзакций PostgreSQL за тест", f"{sb['db_transactions']}", f"{sa['db_transactions']}",
         f"в {sb['db_transactions'] / max(sa['db_transactions'], 1):.0f} раз меньше"),
        ("Строк прочитано PostgreSQL", f"{sb['db_rows_returned']:,}".replace(",", " "),
         f"{sa['db_rows_returned']:,}".replace(",", " "), ""),
        ("CPU контейнера PostgreSQL (среднее / пик), %",
         f"{sb['db_cpu_avg_percent']} / {sb['db_cpu_max_percent']}",
         f"{sa['db_cpu_avg_percent']} / {sa['db_cpu_max_percent']}", ""),
    ]
    single = [
        ("Один клиент без нагрузки: среднее, мс", f"{sb['single_client']['avg_ms']}",
         f"{sa['single_client']['avg_ms']}",
         change(sb['single_client']['avg_ms'], sa['single_client']['avg_ms'])),
        ("Один клиент без нагрузки: 95-й перцентиль, мс", f"{sb['single_client']['p95_ms']}",
         f"{sa['single_client']['p95_ms']}", ""),
    ]
    rows = single + rows
    table = ["| Метрика | До (без кеша) | После (кеш) | Изменение |", "|---|---|---|---|"]
    table += [f"| {' | '.join(row)} |" for row in rows]
    (DOCS / f"results{SUFFIX}.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    print("\n".join(table))


if __name__ == "__main__":
    main()
