import random
import sqlite3
import unittest
from pathlib import Path

from sales.core import Daily, Event, IncrementalReport, rebuild
from sales.data import COLUMNS, load_batches


DEMO = Path(__file__).resolve().parents[1] / "data" / "demo.csv"
HEADER = ",".join(COLUMNS) + "\n"


class ReportTests(unittest.TestCase):
    def test_demo_and_replay(self):
        first, second = load_batches(DEMO.read_text(encoding="utf-8"))
        initial = {"2026-11-26": Daily(1, 12000), "2026-11-27": Daily(1, 8000)}
        final = {"2026-11-26": Daily(2, 15000), "2026-11-27": Daily(1, 8000)}
        state = IncrementalReport()
        history = []
        for batch, expected in [(first, initial), (second, final), (second, final), ([], final)]:
            state.apply(batch)
            history.extend(batch)
            self.assertEqual(state.totals, expected)
            self.assertEqual(rebuild(history), expected)

    def test_empty_and_zero_value(self):
        self.assertEqual(rebuild([]), {})
        state = IncrementalReport()
        state.apply([])
        self.assertEqual(state.totals, {})
        state.apply([Event("free", "2026-11-27", 0)] * 3)
        self.assertEqual(state.totals, {"2026-11-27": Daily(1, 0)})

    def test_reports_at_every_boundary_using_independent_sql_oracle(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE events (id TEXT PRIMARY KEY, day TEXT, amount INTEGER)")
        rng = random.Random(2026)
        universe = [Event(str(i), f"2026-11-{i % 28 + 1:02}", i * 43) for i in range(64)]
        state, history = IncrementalReport(), []
        for _ in range(40):
            batch = rng.choices(universe, k=rng.randint(0, 15))
            conn.executemany("INSERT OR IGNORE INTO events VALUES (?, ?, ?)", batch)
            expected = {
                day: Daily(count, revenue)
                for day, count, revenue in conn.execute(
                    "SELECT day, COUNT(*), SUM(amount) FROM events GROUP BY day"
                )
            }
            history.extend(batch)
            state.apply(batch)
            self.assertEqual(state.totals, expected)
            self.assertEqual(rebuild(history), expected)


class CsvTests(unittest.TestCase):
    def test_utf8_bom_quoted_id_offsets_grouping_and_batch_gaps(self):
        batches = load_batches(
            "\ufeff" + HEADER
            + '2,"a,b",2026-11-27T00:30:00+05:00,15\r\n'
            + '2,"a,b",2026-11-26T19:30:00Z,15\r\n'
            + "5,c,2026-11-26T23:59:59.999999-02:00,0\r\n"
        )
        self.assertEqual(batches, [
            [Event("a,b", "2026-11-26", 15)] * 2, [Event("c", "2026-11-27", 0)]
        ])

    def test_bad_input(self):
        for data, fragment in [
            ("", "header"), (HEADER, "at least one"),
            (HEADER + "1,a,2026-11-26T00:00:00Z\n", "four columns"),
            (HEADER + "0,a,2026-11-26T00:00:00Z,0", "positive integer"),
            (HEADER + "1, ,2026-11-26T00:00:00Z,0", "event_id"),
            (HEADER + "1,a,2026-11-26T00:00:00Z,-1", "nonnegative"),
            (HEADER + "1,a,2026-11-26T00:00:00Z,1.2", "whole number"),
            (HEADER + "1,a,2026-11-26T00:00:00,1", "UTC offset"),
            (HEADER + "1,a,2026-11-32T00:00:00Z,0", "line 2"),
            (HEADER + "1,a,2026-11-26T00:00:00+04:66,1", "UTC offset"),
            (HEADER + '1,"unterminated', "line 2"),
        ]:
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, fragment):
                load_batches(data)

    def test_conflict_and_order(self):
        previous = HEADER + "3,a,2026-11-26T00:00:00Z,8\n"
        for row, fragment in [
            ("2,b,2026-11-27T00:00:00Z,8", "arrival order"),
            ("4,a,2026-11-26T00:00:00Z,9", "Conflicting"),
            ("5,a,2026-11-27T00:00:00Z,8", "Conflicting"),
        ]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, fragment):
                load_batches(previous + row)


if __name__ == "__main__":
    unittest.main()
