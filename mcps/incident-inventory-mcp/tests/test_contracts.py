import unittest

from pydantic import ValidationError

from incident_inventory_mcp.contracts import (
    IncidentCreate,
    InventoryLookup,
    InventoryResponseError,
    StatusUpdate,
    normalize_inventory_stock,
)


class ContractTests(unittest.TestCase):
    def test_incident_create_defaults_open_and_forbids_unknown_fields(self):
        value = IncidentCreate(
            title="Demo failure", description="Fictional test", category="technical_failure",
            origin="internal", branch="central",
        )
        self.assertEqual(value.status, "open")
        with self.assertRaises(ValidationError):
            IncidentCreate(
                title="Demo", description="Fictional", category="other", origin="internal",
                branch="central", administrator=True,
            )
        with self.assertRaises(ValidationError):
            IncidentCreate(
                title="Demo", description="x" * 4001, category="other", origin="internal",
                branch="central",
            )

    def test_status_domain_and_inventory_single_selector(self):
        self.assertEqual(StatusUpdate(status="resolved").status, "resolved")
        with self.assertRaises(ValidationError):
            StatusUpdate(status="closed")
        self.assertEqual(InventoryLookup(sku=" DEMO-1 ").selected_key(), ("sku", "DEMO-1"))
        with self.assertRaises(ValueError):
            InventoryLookup(asset_id=123, name="Demo").selected_key()
        with self.assertRaises(ValidationError):
            InventoryLookup(sku="S" * 129)
        with self.assertRaises(ValidationError):
            InventoryLookup(name="N" * 201)

    def test_inventory_stock_distinguishes_zero_missing_and_ambiguous(self):
        zero_stock = normalize_inventory_stock({
            "id": 812, "sku": "DEMO-CHAIR", "name": "Demo chair", "current_stock": 0,
        })
        self.assertEqual(zero_stock["outcome"], "found")
        self.assertEqual(zero_stock["current_stock"], 0)

        with self.assertRaises(InventoryResponseError) as missing:
            normalize_inventory_stock([])
        self.assertEqual(missing.exception.code, "NOT_FOUND")

        ambiguous = normalize_inventory_stock([
            {"id": 812, "sku": "DEMO-CHAIR-A", "name": "Demo chair", "current_stock": 0},
            {"id": 813, "sku": "DEMO-CHAIR-B", "name": "Demo chair", "current_stock": 4},
        ])
        self.assertEqual(ambiguous["outcome"], "ambiguous")
        self.assertEqual(
            [candidate["asset_id"] for candidate in ambiguous["candidates"]], [812, 813]
        )
        self.assertNotIn("current_stock", ambiguous["candidates"][0])

    def test_inventory_stock_rejects_malformed_or_unbounded_upstream_payloads(self):
        for payload in (
            {"id": 812, "sku": "DEMO-CHAIR", "name": "Demo chair"},
            {"id": 812, "sku": "DEMO-CHAIR", "name": "Demo chair", "current_stock": -1},
            {"id": 812, "sku": "DEMO-CHAIR", "name": "Demo chair", "current_stock": float("inf")},
            [
                {"id": index, "sku": f"DEMO-{index}", "name": "Demo", "current_stock": 1}
                for index in range(1, 12)
            ],
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(InventoryResponseError) as invalid:
                    normalize_inventory_stock(payload)
                self.assertEqual(invalid.exception.code, "INVALID_UPSTREAM_RESPONSE")


if __name__ == "__main__":
    unittest.main()
