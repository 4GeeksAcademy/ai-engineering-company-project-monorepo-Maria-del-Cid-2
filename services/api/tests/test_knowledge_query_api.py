import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")

from fastapi.testclient import TestClient
from app.auth.dependencies import get_current_user, get_repository
from app.main import app
from app.knowledge_base.schemas import KnowledgeQueryResponse


class KnowledgeQueryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_user_override = app.dependency_overrides.get(get_current_user)
        self.user = type("AuthenticatedUser", (), {"id": 42})()
        self.user_override = lambda: self.user
        app.dependency_overrides[get_current_user] = self.user_override
        self.client = TestClient(app)
        self.client.headers["Authorization"] = "Bearer unit-test"

    def tearDown(self) -> None:
        if self.previous_user_override is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = self.previous_user_override

    @patch("app.knowledge_base.router.aquery_with_proposal")
    def test_query_endpoint_returns_only_generated_answer(self, query_mock) -> None:
        query_mock.return_value = KnowledgeQueryResponse(answer="La tarifa est\u00e1ndar es del 22%.")

        response = self.client.post(
            "/api/knowledge/query",
            json={"question": "¿Cuál es la tarifa estándar?"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "La tarifa est\u00e1ndar es del 22%.", "memory_proposal": None, "memory_decision_notice": None})
        query_mock.assert_awaited_once_with("¿Cuál es la tarifa estándar?", user_id=42)

    @patch("app.knowledge_base.router.aquery_with_proposal", side_effect=RuntimeError("secret traceback detail"))
    def test_query_endpoint_hides_internal_failure_details(self, query_mock) -> None:
        response = self.client.post(
            "/api/knowledge/query",
            json={"question": "¿Cuál es la tarifa estándar?"},
        )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(),
            {"detail": "The knowledge agent could not complete the request."},
        )
        self.assertNotIn("secret traceback detail", response.text)

    @patch("app.knowledge_base.router.aquery_with_proposal")
    def test_query_endpoint_rejects_blank_question(self, query_mock) -> None:
        response = self.client.post(
            "/api/knowledge/query",
            json={"question": "   "},
        )

        self.assertEqual(response.status_code, 422)
        query_mock.assert_not_called()

    def test_query_endpoint_requires_authenticated_user(self) -> None:
        del self.client.headers["Authorization"]
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides[get_repository] = lambda: None
        try:
            response = self.client.post(
                "/api/knowledge/query",
                json={"question": "¿Cuál es la tarifa estándar?"},
            )
        finally:
            app.dependency_overrides.pop(get_repository, None)
            app.dependency_overrides[get_current_user] = self.user_override

        self.assertEqual(response.status_code, 401)

    def test_guardrail_summary_returns_only_current_users_counts(self) -> None:
        with patch("app.knowledge_base.router.get_summary", return_value={
            "structural": 2, "content": 3, "security": 1,
        }) as summary_mock:
            response = self.client.get("/api/knowledge/guardrails/summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"activations": {
            "structural": 2, "content": 3, "security": 1,
        }})
        summary_mock.assert_called_once_with(42)

    def test_guardrail_summary_requires_authenticated_user(self) -> None:
        del self.client.headers["Authorization"]
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides[get_repository] = lambda: None
        try:
            response = self.client.get("/api/knowledge/guardrails/summary")
        finally:
            app.dependency_overrides.pop(get_repository, None)
            app.dependency_overrides[get_current_user] = self.user_override

        self.assertEqual(response.status_code, 401)

    @patch("app.knowledge_base.router.trace_repository.list_for_user")
    def test_traces_endpoint_returns_only_current_users_traces(self, list_mock) -> None:
        list_mock.return_value = [{
            "trace_id": "t1", "created_at": "2026-01-01T00:00:00Z",
            "question": "must-not-leak", "context_chunks": [{"text": "private"}],
            "answer": "must-not-leak", "events": [],
        }]

        response = self.client.get("/api/knowledge/traces?limit=10")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"traces": [{
                "trace_id": "t1", "created_at": "2026-01-01T00:00:00Z", "events": [],
            }]}
        )
        self.assertNotIn("must-not-leak", response.text)
        self.assertNotIn("private", response.text)
        list_mock.assert_called_once_with(42, limit=10)

    def test_traces_endpoint_requires_authenticated_user(self) -> None:
        del self.client.headers["Authorization"]
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides[get_repository] = lambda: None
        try:
            response = self.client.get("/api/knowledge/traces")
        finally:
            app.dependency_overrides.pop(get_repository, None)
            app.dependency_overrides[get_current_user] = self.user_override

        self.assertEqual(response.status_code, 401)

    def test_query_endpoint_response_schema_exposes_only_answer(self) -> None:
        operation = app.openapi()["paths"]["/api/knowledge/query"]["post"]
        response_schema = operation["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        component = app.openapi()["components"]["schemas"][
            response_schema["$ref"].rsplit("/", maxsplit=1)[-1]
        ]

        self.assertEqual(set(component["properties"]), {"answer", "memory_proposal", "memory_decision_notice"})
