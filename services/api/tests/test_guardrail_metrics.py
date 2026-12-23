import unittest

from app.knowledge_base.guardrail_metrics import (
    get_summary,
    record_activation,
    reset_for_tests,
)


class GuardrailMetricsTests(unittest.TestCase):
    def setUp(self):
        reset_for_tests()

    def tearDown(self):
        reset_for_tests()

    def test_counts_only_allowlisted_categories_per_user(self):
        record_activation(7, "content")
        record_activation(7, "content")
        record_activation(7, "security")
        record_activation(8, "structural")
        record_activation(7, "unexpected-category")
        record_activation(None, "security")

        self.assertEqual(
            get_summary(7),
            {"structural": 0, "content": 2, "security": 1},
        )
        self.assertEqual(
            get_summary(8),
            {"structural": 1, "content": 0, "security": 0},
        )

    def test_unseen_user_gets_zero_counts(self):
        self.assertEqual(
            get_summary(99),
            {"structural": 0, "content": 0, "security": 0},
        )


if __name__ == "__main__":
    unittest.main()
