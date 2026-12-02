import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from experiments import CASES, Case, batches_of, check_boundaries, export_inputs, export_stream, make_stream
from sales.data import load_batches


class GeneratorTests(unittest.TestCase):
    def test_input_zip_is_byte_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cases.zip"
            with patch("experiments.CASES", (Case("sample", 2, 3, 2),)):
                export_inputs(output, 42)
                first = output.read_bytes()
                export_inputs(output, 42)
                self.assertEqual(output.read_bytes(), first)

    def test_published_inputs_match_summary_and_streams(self):
        root = Path(__file__).resolve().parents[1]
        seed = json.loads((root / "results/environment.json").read_text(encoding="utf-8"))["seed"]
        with (root / "results/summary.csv").open(encoding="utf-8", newline="") as handle:
            summary = {row["scenario"]: row for row in csv.DictReader(handle)}
        with zipfile.ZipFile(root / "data/experiment_inputs.zip") as archive:
            self.assertEqual(sorted(archive.namelist()), sorted(name + ".csv" for name in summary))
            for case in CASES:
                with self.subTest(scenario=case.name):
                    row = summary[case.name]
                    batches = load_batches(archive.read(case.name + ".csv").decode("utf-8"))
                    all_rows = [event for batch in batches for event in batch]
                    expected, late_unique = make_stream(case.history + case.new, case.duplicates,
                                                        case.late, seed)
                    self.assertEqual(all_rows, expected)
                    self.assertEqual(late_unique, int(row["late_unique"]))
                    self.assertEqual(len({e.event_id for e in all_rows}), int(row["unique_ids"]))
                    history = batches[0] if case.history else []
                    updates = batches[1:] if case.history else batches
                    self.assertEqual(len(history), int(row["history_rows"]))
                    self.assertEqual(len(updates), int(row["verified_updates"]))
                    self.assertEqual([len(b) for b in updates],
                                     [len(b) for b in batches_of(expected[len(history):], case.batch)])
                    full_scanned = 0
                    prefix = len(history)
                    for batch in updates:
                        prefix += len(batch)
                        full_scanned += prefix
                    self.assertEqual(full_scanned, int(row["full_rows_scanned"]))
                    self.assertEqual(sum(map(len, updates)), int(row["incremental_rows_scanned"]))

    def test_reproducible_and_prefix_stable(self):
        prefix, _ = make_stream(100, 0.35, 0.4, 42)
        longer, _ = make_stream(120, 0.35, 0.4, 42)
        self.assertEqual(prefix, longer[:100])

    def test_all_replays_retain_first_purchase(self):
        events, late_unique = make_stream(12, 1.0, 1.0, 42)
        self.assertEqual(len(set(events)), 1)
        self.assertEqual(late_unique, 1)
        self.assertLess(events[0].day, "2026-01-01")

    def test_csv_round_trip_and_batch_boundaries(self):
        expected, _ = make_stream(17, 0.5, 0.3, 42)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "data" / "example.csv"
            export_stream(output, 17, 6, 0.5, 0.3, 42)
            self.assertEqual(load_batches(output.read_text(encoding="utf-8")),
                             list(batches_of(expected, 6)))

    def test_invalid_generator_arguments(self):
        for rows, duplicates, late in [(-1, 0, 0), (1, -0.1, 0), (1, 0, 1.1)]:
            with self.assertRaises(ValueError):
                make_stream(rows, duplicates, late, 42)
        with self.assertRaises(ValueError):
            list(batches_of([], 0))
        with self.assertRaises(ValueError):
            export_stream(Path("unused.csv"), 0, 2, 0, 0, 42)

    def test_sql_oracle_detects_wrong_intermediate_report(self):
        events, _ = make_stream(4, 0, 0, 42)
        with patch("experiments.rebuild", return_value={}):
            with self.assertRaisesRegex(AssertionError, "boundary 1"):
                check_boundaries([], list(batches_of(events, 2)))
