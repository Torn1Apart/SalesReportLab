"""Generate reproducible sales streams and compare exact daily reports."""

import argparse
import csv
import gc
import io
import json
import os
import platform
import random
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import List

from sales.core import Daily, Event, IncrementalReport, rebuild


SEED = 2026
ORIGIN = date(2026, 1, 1)


@dataclass(frozen=True)
class Case:
    name: str
    history: int
    new: int
    batch: int
    duplicates: float = 0.15
    late: float = 0.10


CASES = (
    Case("history_1k", 1000, 100, 100),
    Case("history_10k", 10000, 100, 100),
    Case("history_100k", 100000, 100, 100),
    Case("cold_single_batch", 0, 10000, 10000),
    Case("stream_batches_1000", 0, 10000, 1000),
    Case("stream_batches_100", 0, 10000, 100),
    Case("mix_clean", 2000, 2000, 200, 0, 0),
    Case("mix_duplicates", 2000, 2000, 200, 0.5, 0),
    Case("mix_late", 2000, 2000, 200, 0, 0.5),
    Case("mix_combined", 2000, 2000, 200, 0.5, 0.5),
)


def make_stream(rows, duplicate_rate, late_rate, seed):
    if rows < 0 or not 0 <= duplicate_rate <= 1 or not 0 <= late_rate <= 1:
        raise ValueError("Rows must be nonnegative and rates must be in [0, 1].")
    rng = random.Random(seed)
    deliveries: List[Event] = []
    purchases: List[Event] = []
    late_unique = 0
    for index in range(rows):
        if purchases and rng.random() < duplicate_rate:
            deliveries.append(rng.choice(purchases))
            continue
        day = ORIGIN + timedelta(days=index // 500)
        if rng.random() < late_rate:
            day -= timedelta(days=rng.randint(1, 7))
            late_unique += 1
        event = Event(f"S{len(purchases) + 1:08d}", day.isoformat(), rng.randint(1, 50000))
        purchases.append(event)
        deliveries.append(event)
    return deliveries, late_unique


def batches_of(events, size):
    if size < 1:
        raise ValueError("Batch size must be positive.")
    for i in range(0, len(events), size):
        yield events[i:i + size]


def export_stream(path, rows, batch_size, duplicate_rate, late_rate, seed):
    if rows < 1 or batch_size < 1:
        raise ValueError("Rows and batch size must be positive to export a CSV.")
    deliveries, _ = make_stream(rows, duplicate_rate, late_rate, seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        write_event_batches(handle, batches_of(deliveries, batch_size))


def write_event_batches(handle, batches):
    writer = csv.writer(handle)
    writer.writerow(("batch_id", "event_id", "purchased_at", "amount_kzt"))
    for batch_id, batch in enumerate(batches, 1):
        for event in batch:
            writer.writerow((batch_id, event.event_id, event.day + "T12:00:00Z",
                             event.amount_kzt))


def case_inputs(case, seed):
    events, late_unique = make_stream(case.history + case.new, case.duplicates, case.late, seed)
    initial = events[:case.history]
    updates = list(batches_of(events[case.history:], case.batch))
    return events, late_unique, initial, updates


def export_inputs(path, seed):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp_dir:
        staged = Path(temp_dir) / "inputs.zip"
        with zipfile.ZipFile(staged, "w") as archive:
            for case in CASES:
                _, _, initial, updates = case_inputs(case, seed)
                batches = [initial, *updates] if initial else updates
                info = zipfile.ZipInfo(case.name + ".csv")
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                with archive.open(info, "w") as entry:
                    with io.TextIOWrapper(entry, encoding="utf-8", newline="") as text:
                        write_event_batches(text, batches)
        os.replace(staged, path)


def check_boundaries(initial, batches):
    database = sqlite3.connect(":memory:")
    try:
        database.execute("CREATE TABLE sales (id TEXT PRIMARY KEY, day TEXT, amount INTEGER)")
        incremental = IncrementalReport()
        history = []
        for boundary, batch in enumerate([initial, *batches]):
            database.executemany("INSERT OR IGNORE INTO sales VALUES (?, ?, ?)",
                                 ((e.event_id, e.day, e.amount_kzt) for e in batch))
            expected = {day: Daily(count, total) for day, count, total in database.execute(
                "SELECT day, COUNT(*), SUM(amount) FROM sales GROUP BY day")}
            history.extend(batch)
            incremental.apply(batch)
            if incremental.totals != expected or rebuild(history) != expected:
                raise AssertionError(f"Incorrect report at batch boundary {boundary}")
    finally:
        database.close()


def time_full(initial, batches):
    history = list(initial)
    elapsed = 0
    for batch in batches:
        history.extend(batch)
        start = time.perf_counter_ns()
        totals = rebuild(history)
        elapsed += time.perf_counter_ns() - start
        del totals
    return elapsed / 1_000_000


def time_incremental(initial, batches):
    report = IncrementalReport()
    report.apply(initial)
    elapsed = 0
    for batch in batches:
        start = time.perf_counter_ns()
        report.apply(batch)
        elapsed += time.perf_counter_ns() - start
    return elapsed / 1_000_000


def memory_profile(events, initial, batches):
    gc.collect()
    tracemalloc.start()
    try:
        full_result = rebuild(events)
        _, full_peak = tracemalloc.get_traced_memory()
        del full_result
    finally:
        tracemalloc.stop()
    gc.collect()
    tracemalloc.start()
    try:
        report = IncrementalReport()
        report.apply(initial)
        for batch in batches:
            report.apply(batch)
        retained, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return tuple(round(n / 1024, 3) for n in (full_peak, retained, peak))


def measure(case, repeats, seed):
    events, late_unique, initial, batches = case_inputs(case, seed)
    check_boundaries(initial, batches)
    methods = {"full": time_full, "incremental": time_incremental}
    samples = []
    for repeat in range(repeats):
        order = ("incremental", "full") if repeat % 2 else ("full", "incremental")
        row = {"scenario": case.name, "trial": repeat + 1, "first_method": order[0]}
        for name in order:
            row[name + "_ms"] = methods[name](initial, batches)
        samples.append(row)
    full_ms = statistics.median(s["full_ms"] for s in samples)
    incremental_ms = statistics.median(s["incremental_ms"] for s in samples)
    full_peak, retained, inc_peak = memory_profile(events, initial, batches)
    full_scanned = 0
    prefix = len(initial)
    for batch in batches:
        prefix += len(batch)
        full_scanned += prefix
    row = dict(scenario=case.name, history_rows=case.history, new_rows=case.new,
               batch_size=case.batch, updates=len(batches), duplicate_rate=case.duplicates,
               late_rate=case.late, unique_ids=len({e.event_id for e in events}),
               late_unique=late_unique, full_rows_scanned=full_scanned,
               incremental_rows_scanned=case.new, full_ms=round(full_ms, 6),
               incremental_ms=round(incremental_ms, 6), speedup=round(full_ms/incremental_ms, 3),
               full_peak_kib=full_peak, incremental_retained_kib=retained,
               incremental_peak_kib=inc_peak, verified_updates=len(batches))
    return row, samples


def write_rows(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def make_chart(path, summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    history = [r for r in summary if r["scenario"].startswith("history_")]
    fig, ax = plt.subplots(figsize=(7.6, 4.15), layout="constrained")
    for metric, label, color, marker in [
            ("full_ms", "Full rebuild", "#204e78", "o"),
            ("incremental_ms", "Incremental update", "#a04426", "s")]:
        ax.plot(range(len(history)), [r[metric] for r in history], marker=marker,
                linewidth=2.4, markersize=7, color=color, label=label)
    ax.set_yscale("log")
    ax.set_xticks(range(len(history)), [f"{r['history_rows']:,}" for r in history])
    ax.set_xlabel("Previously delivered records")
    ax.set_ylabel("Median update time (ms, log scale)")
    ax.set_title("Time to process 100 additional deliveries", loc="left", pad=12)
    ax.grid(axis="y", which="major", color="#d7dfe5")
    ax.spines[["right", "top"]].set_visible(False)
    ax.legend(loc="best", frameon=False)
    fig.savefig(path, dpi=210, facecolor="white")
    plt.close(fig)


def run(output, repeats, seed):
    if repeats < 1:
        raise ValueError("At least one timing repeat is required.")
    output.mkdir(parents=True, exist_ok=True)
    summary, trials = [], []
    for case in CASES:
        result, samples = measure(case, repeats, seed)
        summary.append(result)
        trials.extend(samples)
        print(f"{case.name:22s}  full {result['full_ms']:10.4f} ms  "
              f"incremental {result['incremental_ms']:10.4f} ms", flush=True)
    write_rows(output / "summary.csv", summary)
    write_rows(output / "trials.csv", trials)
    with (output / "environment.json").open("w", encoding="utf-8") as f:
        json.dump(dict(python=sys.version.split()[0], implementation=platform.python_implementation(),
                       os=platform.platform(), architecture=platform.machine(),
                       processor=platform.processor(), logical_cpus=os.cpu_count(), seed=seed,
                       repeats=repeats, timer="perf_counter_ns", memory="tracemalloc",
                       time_unit="milliseconds; median total of post-history update calls",
                       full_peak_kib="Peak during a separate rebuild of the final input.",
                       incremental_retained_kib="Retained after processing the full stream.",
                       incremental_peak_kib="Peak while building state across all batches.",
                       exclusions="Input event objects, lists, initial history processing for timed warm cases, CSV parsing, I/O, SQL validation, rendering. Memory excludes preallocated input.",
                       late_rate="Target fraction of first-time purchases backdated by 1 to 7 days.",
                       duplicate_rate="Target probability of replay after the first purchase.",
                       verified_updates="All measured boundaries also matched an independent SQLite GROUP BY oracle.",
                       order="Alternates between repeats; a prior untimed correctness pass exercises both methods."),
                  f, indent=2)
        f.write("\n")
    make_chart(output / "history_scaling.png", summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    bench = sub.add_parser("run", help="Run timed and memory comparisons")
    bench.add_argument("--output", type=Path, default=Path(__file__).parent / "results")
    bench.add_argument("--repeats", type=int, default=5)
    export = sub.add_parser("export-inputs", help="Package every benchmark input CSV into a ZIP")
    export.add_argument("--output", type=Path,
                        default=Path(__file__).parent / "data" / "experiment_inputs.zip")
    generate = sub.add_parser("generate", help="Generate a CSV for the app")
    generate.add_argument("--output", type=Path, required=True)
    generate.add_argument("--rows", type=int, default=1000)
    generate.add_argument("--batch-size", type=int, default=100)
    generate.add_argument("--duplicate-rate", type=float, default=0.15)
    generate.add_argument("--late-rate", type=float, default=0.10)
    for command in (generate, bench, export):
        command.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    try:
        if args.command == "run":
            run(args.output, args.repeats, args.seed)
        elif args.command == "export-inputs":
            export_inputs(args.output, args.seed)
        else:
            export_stream(args.output, args.rows, args.batch_size, args.duplicate_rate,
                          args.late_rate, args.seed)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
