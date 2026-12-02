import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]


class UploadedCSV(BytesIO):
    def __init__(self, data, file_id):
        super().__init__(data)
        self.file_id = file_id


class SalesReportAppTests(unittest.TestCase):
    def setUp(self):
        self.ui = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        self.assertFalse(self.ui.exception)

    def metrics(self):
        return {metric.label: metric.value for metric in self.ui.metric}

    def test_demo_update_replay_and_reset(self):
        self.assertEqual(self.metrics()["Revenue (KZT)"], "20,000")
        self.ui.button(key="next_batch").click().run()
        report = self.ui.dataframe[1].value
        self.assertEqual(report["Purchases"].tolist(), [2, 1])
        self.assertEqual(report["Revenue (KZT)"].tolist(), ["15,000", "8,000"])
        self.assertEqual(self.ui.dataframe[2].value["Records scanned"].tolist(), [4, 2])
        self.assertTrue(self.ui.button(key="next_batch").disabled)
        self.ui.button(key="replay_batch").click().run()
        self.assertEqual(self.metrics()["Unique purchases"], "3")
        self.assertEqual(self.metrics()["Revenue (KZT)"], "23,000")
        self.assertEqual(self.ui.dataframe[2].value["Records scanned"].tolist(), [6, 2])
        self.ui.button(key="reset_report").click().run()
        self.assertEqual(self.metrics()["Batches processed"], "1 / 2")
        self.assertFalse(self.ui.exception)

    def test_upload_invalid_then_valid_csv(self):
        self.ui.radio[0].set_value("Upload CSV").run()
        self.assertTrue(self.ui.info)
        with patch("streamlit.file_uploader", return_value=UploadedCSV(b"x", "invalid")):
            self.ui.run()
            self.assertIn("Expected the CSV header", self.ui.error[0].value)
        example = UploadedCSV((ROOT / "data" / "demo.csv").read_bytes(), "sample")
        with patch("streamlit.file_uploader", return_value=example):
            self.ui.run()
            self.assertEqual(self.metrics()["Batches processed"], "0 / 2")
            self.assertTrue(self.ui.button(key="replay_batch").disabled)
            self.ui.button(key="next_batch").click().run()
            self.assertEqual(self.metrics()["Revenue (KZT)"], "20,000")
            self.ui.button(key="reset_report").click().run()
            self.assertEqual(self.metrics()["Batches processed"], "0 / 2")
            self.assertFalse(self.ui.exception)
