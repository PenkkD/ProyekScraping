import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import agency_prospect_filter as filter


class AgencyProspectFilterTests(unittest.TestCase):
    def base_row(self):
        return {
            "name": "Example Business",
            "category": "plumbing",
            "website": "https://example.com",
            "osm_type": "node",
            "osm_id": "999",
            "verification_status": "AUTO_VERIFIED",
            "audit_status": "200",
            "website_status": "ACTIVE",
            "lead_status": "HIGH",
            "qualification_score": "8",
            "manual_decision": "",
            "agency_prospect_status": "",
        }

    def test_economy_plumbing_is_sales_ready(self):
        row = self.base_row()
        row.update({
            "name": "Economy Plumbing Services, LLC",
            "osm_id": "13167390159",
            "lead_status": "MEDIUM",
            "qualification_score": "4",
        })
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "SALES_READY"
        )

    def test_kidd_roofing_is_sales_ready(self):
        row = self.base_row()
        row.update({
            "name": "Kidd Roofing",
            "category": "roofing",
            "osm_id": "5157843388",
            "qualification_score": "10",
        })
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "SALES_READY"
        )

    def test_sales_ready_requires_exact_osm_identity(self):
        row = self.base_row()
        row["osm_id"] = "999"
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "REVIEW_REQUIRED"
        )

    def test_manual_rejection_has_priority(self):
        row = self.base_row()
        row.update({
            "manual_decision": "REJECT_AS_LEAD",
            "osm_id": "13167390159",
        })
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "EXCLUDED"
        )

    def test_manual_review_blocks_sales_ready(self):
        row = self.base_row()
        row.update({
            "manual_decision": "MANUAL_REVIEW",
            "osm_id": "5157843388",
        })
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "REVIEW_REQUIRED"
        )

    def test_low_lead_is_not_qualified(self):
        row = self.base_row()
        row.update({"lead_status": "LOW", "qualification_score": "2"})
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "NOT_QUALIFIED"
        )

    def test_failed_audit_requires_review(self):
        row = self.base_row()
        row["audit_status"] = "ERROR"
        self.assertEqual(
            filter.classify(row)["eligibility_status"], "REVIEW_REQUIRED"
        )


if __name__ == "__main__":
    unittest.main()
