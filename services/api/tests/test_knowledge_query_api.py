import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")

from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user, get_repository
from app.main import app


class KnowledgeQueryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_user_override = app.dependency_overrides.get(get_current_user)
        self.user_override = lambda: object()
        app.dependency_overrides[get_current_user] = self.user_override
        self.client = TestClient(app)

    def tearDown(self) -> None:
        if self.previous_user_override is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = self.previous_user_override

    @patch("app.knowledge_base.router.query")
    def test_query_endpoint_returns_only_generated_answer(self, query_mock) -> None:
        query_mock.return_value = "La tarifa estándar es del 22%."

        response = self.client.post(
            "/api/knowledge/query",
            json={"question": "¿Cuál es la tarifa estándar?"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "La tarifa estándar es del 22%."})
        query_mock.assert_called_once_with("¿Cuál es la tarifa estándar?")

    @patch("app.knowledge_base.router.query")
    def test_query_endpoint_rejects_blank_question(self, query_mock) -> None:
        response = self.client.post(
            "/api/knowledge/query",
            json={"question": "   "},
        )

        self.assertEqual(response.status_code, 422)
        query_mock.assert_not_called()

    def test_query_endpoint_requires_authenticated_user(self) -> None:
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

    def test_query_endpoint_response_schema_exposes_only_answer(self) -> None:
        operation = app.openapi()["paths"]["/api/knowledge/query"]["post"]
        response_schema = operation["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        component = app.openapi()["components"]["schemas"][
            response_schema["$ref"].rsplit("/", maxsplit=1)[-1]
        ]

        self.assertEqual(set(component["properties"]), {"answer"})
