"""Offline graph evaluations: replace the HTTP transport, not the tools."""

import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx
from pydantic import SecretStr

from app.knowledge_base.pipeline import aquery


class SupportToolHttpTests(IsolatedAsyncioTestCase):
    async def evaluate(self, question, handler):
        requests = []
        token = SecretStr("unit-test-bearer")
        client = httpx.AsyncClient

        async def respond(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer unit-test-bearer")
            requests.append(request)
            return await handler(request)

        def make_client(**options):
            return client(transport=httpx.MockTransport(respond), **options)

        with (
            patch("app.knowledge_base.live_tools.httpx.AsyncClient", make_client),
            patch("app.knowledge_base.pipeline.retrieve") as retrieve,
            patch("app.knowledge_base.pipeline.generate_answer") as generate,
            patch("app.knowledge_base.traces.trace_repository.save") as save,
        ):
            answer = await aquery(question, user_id=1, bearer=token)
            retrieve.assert_not_called()
            generate.assert_not_called()
            self.assertEqual(len(requests), 1)
            return answer, requests[0].url, save.call_args.kwargs["events"]

    async def test_ticket_dates_and_origin_come_only_from_incident_detail(self):
        async def detail(request):
            return httpx.Response(200, json={
                "id": 42, "title": "Ticket de prueba", "description": "Detalle no solicitado",
                "category": "data_quality", "origin": "branch", "status": "in_progress",
                "branch": "central", "created_at": "2026-01-03T08:15:00Z",
                "updated_at": "2026-02-04T20:45:00Z",
            })

        answer, url, events = await self.evaluate(
            "¿Cuándo se creó el ticket 42 y cuál es su origen y categoría?", detail,
        )
        self.assertEqual(url.path, "/api/incidents/42")
        self.assertIn("2026-01-03 08:15", answer)
        self.assertIn("Origen: Sede", answer)
        self.assertIn("Categoría: Calidad de datos", answer)
        self.assertNotIn("2026-02-04", answer)
        self.assertNotIn("Detalle no solicitado", answer)
        self.assertEqual(events[-1]["outcome"], "success")

    async def test_stock_by_sku_distinguishes_zero_from_absence_and_ambiguity(self):
        product = dict(id=7, sku="NX-1", name="Teclado", category="IT", office="Valencia",
                       currency="EUR", current_stock=0)
        for rows, expected, outcome in (
            ([product], "0 unidades", "success"),
            ([], "No se ha encontrado", "recovered"),
            ([product, dict(product, id=8)], "varias coincidencias", "recovered"),
        ):
            with self.subTest(outcome=expected):
                async def matches(request):
                    return httpx.Response(200, json=rows)

                answer, url, events = await self.evaluate("¿Hay stock del SKU NX-1?", matches)
                self.assertEqual(url.path, "/api/inventory/products/lookup")
                self.assertEqual(dict(url.params), {"field": "sku", "value": "NX-1"})
                self.assertIn(expected, answer)
                self.assertEqual(events[-1]["outcome"], outcome)

    async def test_backend_errors_reach_recovery_without_using_rag(self):
        for code, reason in ((401, "access_denied"), (403, "access_denied"), (404, "not_found"),
                             (503, "unavailable"), (200, "invalid_response"), (None, "unavailable")):
            with self.subTest(code=code):
                async def failure(request):
                    if code is None:
                        raise httpx.ConnectError("private diagnostic", request=request)
                    return httpx.Response(code, json={"detail": "private diagnostic"})

                answer, _, events = await self.evaluate("Estado del ticket 42", failure)
                self.assertNotIn("private diagnostic", answer)
                self.assertNotIn("private diagnostic", str(events))
                self.assertIn(reason, [e.get("outcome") for e in events if e["type"] == "source"])
                self.assertEqual(events[-1]["outcome"], "recovered")

    async def test_slow_http_read_is_cancelled_at_three_seconds(self):
        elapsed = []

        async def slow(request):
            loop = asyncio.get_running_loop()
            start = loop.time()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                elapsed.append(loop.time() - start)
                raise
            self.fail("HTTP read was not cancelled")

        answer, _, events = await self.evaluate("Estado del ticket 42", slow)
        self.assertIn("no respondió a tiempo", answer)
        self.assertEqual(len(elapsed), 1)
        self.assertAlmostEqual(elapsed[0], 3.0, delta=0.5)
        self.assertEqual(events[-1]["outcome"], "recovered")
