import unittest

from pydantic import ValidationError

from incident_inventory_mcp.contracts import IncidentCreate, InventoryLookup, StatusUpdate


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

    def test_status_domain_and_inventory_single_selector(self):
        self.assertEqual(StatusUpdate(status="resolved").status, "resolved")
        with self.assertRaises(ValidationError):
            StatusUpdate(status="closed")
        self.assertEqual(InventoryLookup(sku=" DEMO-1 ").selected_key(), ("sku", "DEMO-1"))
        with self.assertRaises(ValueError):
            InventoryLookup(asset_id=123, name="Demo").selected_key()


if __name__ == "__main__":
    unittest.main()
