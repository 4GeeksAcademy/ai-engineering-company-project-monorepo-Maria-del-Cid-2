import json
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from app.knowledge_base.traces import KnowledgeTraceRepository


class KnowledgeTracePrivacyTests(unittest.TestCase):
    def test_save_persists_only_allowlisted_event_metadata(self):
        cursor = MagicMock()
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        repo = KnowledgeTraceRepository(connect=lambda _: connection)
        events = [{
            "sequence": 1, "type": "guardrail", "category": "content",
            "reason": "restricted_commercial_information", "question": "sensitive question",
            "answer": "sensitive answer", "arbitrary": "private text",
        }]
        with patch.dict("os.environ", {"TELEMETRY_DATABASE_URL": "postgresql://test"}):
            repo.save(42, "sensitive question", [{"text": "private RAG"}], "sensitive answer", events=events,
                      now=datetime(2026, 1, 1, tzinfo=timezone.utc))

        params = cursor.execute.call_args[0][1]
        self.assertEqual(params[4], "")
        self.assertEqual(params[5].obj, [])
        safe_events = params[7].obj
        self.assertEqual(safe_events, [{
            "sequence": 1, "type": "guardrail", "category": "content",
            "reason": "restricted_commercial_information",
        }])
        serialized = json.dumps(params, default=str)
        for sensitive in ("sensitive question", "sensitive answer", "private RAG", "private text"):
            self.assertNotIn(sensitive, serialized)

    def test_list_returns_no_content_fields(self):
        cursor = MagicMock()
        cursor.fetchall.return_value = [("trace-id", datetime(2026, 1, 1, tzinfo=timezone.utc),
                                         [{"type": "guardrail", "category": "content"}])]
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        repo = KnowledgeTraceRepository(connect=lambda _: connection)
        with patch.dict("os.environ", {"TELEMETRY_DATABASE_URL": "postgresql://test"}):
            result = repo.list_for_user(42)
        self.assertEqual(set(result[0]), {"trace_id", "created_at", "events"})
        self.assertEqual(result[0]["events"][0]["category"], "content")


if __name__ == "__main__":
    unittest.main()
