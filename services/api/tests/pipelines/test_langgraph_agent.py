from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from langgraph.graph import END, START

from app.knowledge_base.documents import KnowledgeChunk
from app.knowledge_base.pipeline import (
    generate_response,
    _rag_graph,
    knowledge_graph,
    query,
    retrieve_context,
)


class KnowledgeGraphTests(unittest.TestCase):
    def test_graph_is_compiled_and_has_expected_nodes_and_edges(self) -> None:
        self.assertTrue(hasattr(knowledge_graph, "invoke"))
        graph = _rag_graph.get_graph()
        self.assertEqual(
            {name for name in graph.nodes if name not in {START, END}},
            {"retrieve_context", "generate_response"},
        )
        edges = {(edge.source, edge.target) for edge in graph.edges}
        self.assertIn((START, "retrieve_context"), edges)
        self.assertIn(("retrieve_context", "generate_response"), edges)
        self.assertIn(("generate_response", END), edges)

    @patch("app.knowledge_base.pipeline.retrieve")
    def test_retrieve_node_writes_chunks_only(self, retrieve_mock) -> None:
        chunks = [KnowledgeChunk("p1", "policy.md", "Fees", "22 percent")]
        retrieve_mock.return_value = chunks

        result = retrieve_context({"question": "What is the fee?"})

        self.assertEqual(result, {"context_chunks": chunks})
        retrieve_mock.assert_called_once_with("What is the fee?")

    @patch("app.knowledge_base.pipeline.generate_answer")
    def test_generate_node_receives_question_and_retrieved_chunks(self, generate_mock) -> None:
        chunks = [KnowledgeChunk("p1", "policy.md", "Fees", "22 percent")]
        generate_mock.return_value = "22 percent"

        result = generate_response({"question": "fee?", "context_chunks": chunks})

        self.assertEqual(result, {"answer": "22 percent"})
        generate_mock.assert_called_once_with("fee?", chunks, [], on_guardrail=unittest.mock.ANY)

    @patch("app.knowledge_base.pipeline.record_activation")
    @patch("app.knowledge_base.pipeline.generate_answer")
    def test_output_guardrail_callback_records_user_category(self, generate_mock, record_mock) -> None:
        def trigger_output_guardrail(*args, on_guardrail, **kwargs):
            on_guardrail("security", "sensitive_output_detected")
            return "safe fallback"

        generate_mock.side_effect = trigger_output_guardrail
        result = generate_response({"question": "ticket 1", "memory_user_id": 42})

        self.assertEqual(result, {"answer": "safe fallback"})
        record_mock.assert_called_once_with(42, "security")

    @patch("app.knowledge_base.pipeline.generate_answer", return_value="answer")
    @patch("app.knowledge_base.pipeline.retrieve")
    def test_invocation_orders_retrieval_before_generation(self, retrieve_mock, generate_mock) -> None:
        events: list[str] = []
        chunks = [KnowledgeChunk("p1", "policy.md", "Fees", "22 percent")]

        def retrieve_side_effect(question: str) -> list[KnowledgeChunk]:
            events.append("retrieve")
            return chunks

        def generate_side_effect(
            question: str, context: list[KnowledgeChunk], memories: list[dict], **kwargs
        ) -> str:
            events.append("generate")
            return "answer"

        retrieve_mock.side_effect = retrieve_side_effect
        generate_mock.side_effect = generate_side_effect
        result = asyncio.run(knowledge_graph.ainvoke({"question": "fee?"}))

        self.assertEqual(events, ["retrieve", "generate"])
        self.assertEqual(result["context_chunks"], chunks)
        self.assertEqual(result["answer"], "answer")

    @patch("app.knowledge_base.pipeline.generate_answer", return_value="answer from model")
    @patch("app.knowledge_base.pipeline.retrieve")
    def test_query_returns_generated_answer_not_chunk_text(self, retrieve_mock, generate_mock) -> None:
        retrieve_mock.return_value = [
            KnowledgeChunk("p1", "policy.md", "Fees", "RAW RETRIEVED TEXT")
        ]

        result = query("fee?")

        self.assertEqual(result, "answer from model")
        self.assertNotEqual(result, "RAW RETRIEVED TEXT")
        generate_mock.assert_called_once()

    @patch("app.knowledge_base.traces.trace_repository.save")
    @patch("app.knowledge_base.pipeline.generate_answer", return_value="22 percent")
    @patch("app.knowledge_base.pipeline.retrieve")
    def test_authenticated_run_persists_metadata_only_trace(
        self, retrieve_mock, generate_mock, save_mock
    ) -> None:
        chunk = KnowledgeChunk("p1", "nexova-pricing-model.es.md", "Fees", "22 percent")
        retrieve_mock.return_value = [chunk]

        result = query("What is the fee?", user_id=42)

        self.assertEqual(result, "22 percent")
        save_mock.assert_called_once_with(
            42,
            "What is the fee?",
            [],
            "",
            events=unittest.mock.ANY,
        )
        events = save_mock.call_args.kwargs["events"]
        self.assertEqual(
            [(e["source"], e["phase"]) for e in events if e["type"] == "source"],
            [("rag", "started"), ("rag", "completed")],
        )
        self.assertEqual(events[-1]["outcome"], "success")

    def test_empty_question_fails_before_graph_execution(self) -> None:
        with patch("app.knowledge_base.pipeline.knowledge_graph.ainvoke") as invoke_mock:
            with self.assertRaisesRegex(ValueError, "cannot be empty"):
                query("   ")
        invoke_mock.assert_not_called()

    @patch("app.knowledge_base.pipeline.retrieve", side_effect=RuntimeError("retrieval failed"))
    def test_node_failure_propagates_without_fabricating_answer(self, retrieve_mock) -> None:
        with self.assertRaisesRegex(RuntimeError, "retrieval failed"):
            asyncio.run(knowledge_graph.ainvoke({"question": "fee?"}))


if __name__ == "__main__":
    unittest.main()
