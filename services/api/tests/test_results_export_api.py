"""Tests for task-scoped asynchronous analysis CSV exports."""

import csv
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


ROOT = Path(__file__).parents[3]
DATASET = ROOT / "scripts" / "incidents-nexova.csv"
TASK_ID = "8fa7f66f-bad9-4585-ae8d-bb19e2b38666"
RESULT = {
    "total_records": 100,
    "valid_records": 96,
    "invalid_records": 4,
    "by_category": {"ACCESS": 30},
    "by_status": {"OPEN": 40},
    "satisfaction_distribution": {"4": 10},
    "average_satisfaction": 3.84,
    "invalid_by_type": {"missing_client_company": 4},
}


class TaskResultExportApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.csv_bytes = DATASET.read_bytes()

    @patch("app.main.AsyncResult")
    def test_export_before_task_completion_returns_not_found(self, async_result) -> None:
        async_result.return_value.state = "PENDING"
        response = self.client.get(f"/api/incidents/tasks/{TASK_ID}/export")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Completed analysis result not found")

    @patch("app.main.analyze_incidents_task.apply_async")
    def test_upload_is_accepted_then_task_result_exports_as_csv(self, enqueue) -> None:
        enqueue.return_value.id = TASK_ID
        accepted = self.client.post(
            "/api/incidents/analyze",
            files={"file": ("incidents.csv", self.csv_bytes, "text/csv")},
        )
        self.assertEqual(accepted.status_code, 202)
        self.assertEqual(accepted.json(), {"task_id": TASK_ID})

        with patch("app.main.AsyncResult") as async_result:
            async_result.return_value.state = "SUCCESS"
            async_result.return_value.result = RESULT
            response = self.client.get(f"/api/incidents/tasks/{TASK_ID}/export")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertIn("metric,dimension,value", response.text)
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertIn({"metric": "total_records", "dimension": "all", "value": "100"}, rows)
        self.assertIn({"metric": "valid_records", "dimension": "all", "value": "96"}, rows)
        self.assertIn({"metric": "invalid_records", "dimension": "all", "value": "4"}, rows)
        self.assertIn(
            {"metric": "average_satisfaction", "dimension": "closed_tickets", "value": "3.84"},
            rows,
        )

    @patch("app.main.AsyncResult")
    def test_export_contains_all_aggregate_dimensions(self, async_result) -> None:
        async_result.return_value.state = "SUCCESS"
        async_result.return_value.result = RESULT
        response = self.client.get(f"/api/incidents/tasks/{TASK_ID}/export")

        self.assertEqual(response.status_code, 200)
        metrics = {row["metric"] for row in csv.DictReader(io.StringIO(response.text))}
        self.assertTrue({
            "records_by_category",
            "records_by_status",
            "satisfaction_distribution",
            "invalid_by_type",
        }.issubset(metrics))

    @patch("app.main.AsyncResult")
    def test_export_contains_no_sensitive_or_raw_fields(self, async_result) -> None:
        async_result.return_value.state = "SUCCESS"
        async_result.return_value.result = RESULT
        response = self.client.get(f"/api/incidents/tasks/{TASK_ID}/export")

        for sensitive in ("customer_email", "@", "ticket_id", "description"):
            self.assertNotIn(sensitive, response.text)

    @patch("app.main.analyze_incidents_task.apply_async")
    def test_each_upload_is_exported_by_its_own_task_id(self, enqueue) -> None:
        enqueue.side_effect = [
            type("Task", (), {"id": TASK_ID})(),
            type("Task", (), {"id": "91fefbd0-d141-4c90-8d55-32242af8b260"})(),
        ]
        first = self.client.post(
            "/api/incidents/analyze",
            files={"file": ("first.csv", self.csv_bytes, "text/csv")},
        )
        second = self.client.post(
            "/api/incidents/analyze",
            files={"file": ("second.csv", self.csv_bytes, "text/csv")},
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertNotEqual(first.json()["task_id"], second.json()["task_id"])


if __name__ == "__main__":
    unittest.main()
