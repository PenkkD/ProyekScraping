import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lead_engine.src.business_verification import make_decision
from lead_engine.src.business_verification import requires_manual_action
from lead_engine.src.lead_qualification import (
    MANUAL_WEBSITE_STATUS,
    qualify_lead,
)
from lead_engine.src.lighthouse_audit import (
    ISSUE_FIELDS,
    OPPORTUNITY_FIELDS,
    RESULT_FIELDS,
    extract_issues,
    extract_opportunities,
    load_businesses,
    main as lighthouse_main,
)
from lead_engine.src.manual_business_decisions import (
    LEDGER_FILE,
    apply_manual_decision,
    load_manual_decisions,
    normalize_osm_identity,
)


class ManualBusinessDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.decisions = load_manual_decisions()

    def test_six_seeded_decisions_load(self):
        self.assertEqual(len(self.decisions), 6)
        expected = {
            ("node", "14077949201"): "KEEP",
            ("node", "3857696302"): "MANUAL_REVIEW",
            ("node", "5376076429"): "REJECT_AS_LEAD",
            ("node", "5376274131"): "REJECT_AS_LEAD",
            ("way", "584933755"): "REJECT_AS_LEAD",
            ("way", "1396251743"): "REJECT_AS_LEAD",
        }
        self.assertEqual(
            {key: row["decision"] for key, row in self.decisions.items()},
            expected,
        )

    def test_seed_snapshots_match_original_raw_rows(self):
        raw_path = LEDGER_FILE.parents[1] / "raw" / "austin_businesses.csv"
        with raw_path.open(encoding="utf-8-sig", newline="") as file:
            raw_rows = list(csv.DictReader(file))
        raw_by_key = {
            (row["osm_type"], row["osm_id"]): row
            for row in raw_rows
            if row.get("osm_type") and row.get("osm_id")
        }

        for key, decision in self.decisions.items():
            source = raw_by_key[key]
            for field in ("name", "category", "address", "website"):
                self.assertEqual(
                    decision[f"source_{field}"],
                    source.get(field, ""),
                    (key, field),
                )

    def test_exact_osm_identity_matches(self):
        row = apply_manual_decision(
            {
                "osm_type": "node",
                "osm_id": "14077949201",
                "name": "Lantz Home Services",
                "category": "plumbing",
                "address": "1114 STE 200 West 5th Street 78703",
                "website": "https://www.lantzhomeservices.com/",
            },
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "KEEP")
        self.assertEqual(row["manual_decision_match_status"], "APPLIED")

    def test_same_name_different_osm_id_does_not_match(self):
        row = apply_manual_decision(
            {
                "name": "Lantz Home Services",
                "osm_type": "node",
                "osm_id": "99999999999",
            },
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "")
        self.assertEqual(row["manual_decision_match_status"], "NO_DECISION")

    def test_same_website_different_osm_id_does_not_match(self):
        row = apply_manual_decision(
            {
                "website": "https://www.lantzhomeservices.com/",
                "osm_type": "node",
                "osm_id": "99999999999",
            },
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "")
        self.assertEqual(row["manual_decision_match_status"], "NO_DECISION")

    def test_missing_osm_identity_fails_closed(self):
        row = apply_manual_decision(
            {"name": "Lantz Home Services", "website": "https://example.com"},
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "")
        self.assertEqual(
            row["manual_decision_match_status"],
            "IDENTITY_MISSING",
        )
        self.assertEqual(
            row["agency_prospect_status"],
            "IDENTITY_MISSING_REVIEW",
        )
        self.assertIsNone(normalize_osm_identity({"osm_type": "node"}))

    def test_changed_source_snapshot_requires_manual_review(self):
        row = apply_manual_decision(
            {
                "name": "Lantz Home Services",
                "osm_type": "node",
                "osm_id": "14077949201",
                "category": "plumbing",
                "address": "Changed address",
                "website": "https://www.lantzhomeservices.com/",
                "verification_status": "NEEDS_REVIEW",
            },
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "KEEP")
        self.assertEqual(row["manual_snapshot_status"], "SOURCE_CHANGED")
        self.assertEqual(row["manual_decision_match_status"], "SOURCE_CHANGED")
        self.assertEqual(row["agency_prospect_status"], "SOURCE_CHANGED_REVIEW")
        self.assertTrue(requires_manual_action(row))

    def test_keep_does_not_change_machine_status_or_score(self):
        decisions = {key: dict(value) for key, value in self.decisions.items()}
        decisions[("node", "14077949201")]["source_website"] = (
            "https://active.example/"
        )
        machine_row = qualify_lead(
            {
                "name": "Lantz Home Services",
                "osm_type": "node",
                "osm_id": "14077949201",
                "website": "https://active.example/",
                "category": "plumbing",
                "address": "1114 STE 200 West 5th Street 78703",
                "status": "SUCCESS",
                "performance_score": "45",
                "seo_score": "100",
                "accessibility_score": "100",
                "best_practices_score": "100",
                "largest_contentful_paint": "1 s",
                "total_blocking_time": "100 ms",
            },
            [],
            [],
        )
        before = dict(machine_row)
        machine_row.update({
            "osm_type": "node",
            "osm_id": "14077949201",
            "verification_status": "NEEDS_REVIEW",
        })
        before.update({"verification_status": "NEEDS_REVIEW"})
        row = apply_manual_decision(machine_row, decisions)
        self.assertEqual(row["verification_status"], "NEEDS_REVIEW")
        self.assertEqual(row["qualification_score"], before["qualification_score"])
        self.assertEqual(row["lead_status"], before["lead_status"])
        self.assertEqual(row["osm_type"], "node")
        self.assertEqual(row["osm_id"], "14077949201")
        self.assertEqual(row["agency_prospect_status"], "CONTINUE_QUALIFICATION")

    def test_manual_review_is_not_agency_ready(self):
        row = apply_manual_decision(
            {
                "name": "Austin Air Conditioning & Repair",
                "osm_type": "node",
                "osm_id": "3857696302",
                "category": "hvac",
                "address": "1505 West 6th Street Austin TX 78703",
                "website": "https://acrepairaustin.org/",
                "verification_status": "NEEDS_REVIEW",
            },
            self.decisions,
        )
        self.assertEqual(row["manual_decision"], "MANUAL_REVIEW")
        self.assertEqual(
            row["agency_prospect_status"],
            "PENDING_MANUAL_REVIEW",
        )

    def test_austin_air_manual_review_does_not_force_website_dead(self):
        original = qualify_lead(
            {
                "name": "Austin Air Conditioning & Repair",
                "category": "hvac",
                "address": "1505 West 6th Street Austin TX 78703",
                "website": "https://acrepairaustin.org/",
                "osm_type": "node",
                "osm_id": "3857696302",
                "status": "ERROR",
            },
            [],
            [],
        )
        original["verification_status"] = "NEEDS_REVIEW"
        row = apply_manual_decision(original, self.decisions)

        self.assertNotEqual(row["website_status"], "DEAD")
        self.assertEqual(row["website_status"], "UNKNOWN")
        self.assertEqual(row["manual_decision"], "MANUAL_REVIEW")
        self.assertEqual(row["agency_prospect_status"], "PENDING_MANUAL_REVIEW")
        self.assertEqual(row["verification_status"], "NEEDS_REVIEW")

    def test_both_bluebonnet_rejections_do_not_force_website_dead(self):
        records = [
            {
                "name": "Bluebonnet Roofers",
                "category": "roofing",
                "address": "3600 Bee Caves Road Austin TX 78746",
                "website": "https://austin.bluebonnetroofers.com/locations/austin-tx-78746/",
                "osm_type": "node",
                "osm_id": "5376076429",
            },
            {
                "name": "Bluebonnet Roofers",
                "category": "roofing",
                "address": "5508 Parkcrest Drive Austin TX 78731",
                "website": "https://austin.bluebonnetroofers.com/locations/austin-tx-78731/",
                "osm_type": "node",
                "osm_id": "5376274131",
            },
        ]

        for business in records:
            with self.subTest(osm_id=business["osm_id"]):
                original = qualify_lead(
                    {**business, "status": "ERROR"},
                    [],
                    [],
                )
                original["verification_status"] = "NEEDS_REVIEW"
                row = apply_manual_decision(original, self.decisions)

                self.assertNotEqual(row["website_status"], "DEAD")
                self.assertEqual(row["website_status"], "UNKNOWN")
                self.assertEqual(row["manual_decision"], "REJECT_AS_LEAD")
                self.assertEqual(row["agency_prospect_status"], "EXCLUDED")
                self.assertEqual(row["verification_status"], "NEEDS_REVIEW")
                self.assertEqual(row["qualification_type"], "NEEDS_RECHECK")

    def test_unrelated_lantz_website_override_is_preserved(self):
        row = qualify_lead(
            {
                "website": "https://www.lantzhomeservices.com/",
                "status": "ERROR",
            },
            [],
            [],
        )

        self.assertEqual(set(MANUAL_WEBSITE_STATUS), {"lantzhomeservices.com"})
        self.assertEqual(row["website_status"], "BOT_PROTECTED")
        self.assertEqual(row["lead_status"], "UNKNOWN")
        self.assertEqual(row["qualification_score"], "")

    def test_qualification_score_remains_unchanged_for_unmapped_active_site(self):
        row = qualify_lead(
            {
                "name": "Scoring Control",
                "website": "https://scoring-control.example/",
                "status": "SUCCESS",
                "performance_score": "49",
                "seo_score": "100",
                "accessibility_score": "100",
                "best_practices_score": "100",
                "largest_contentful_paint": "1 s",
                "total_blocking_time": "100 ms",
            },
            [],
            [],
        )

        self.assertEqual(row["qualification_score"], 3)
        self.assertEqual(row["lead_status"], "LOW")

    def test_reject_excludes_without_deleting_or_marking_dead(self):
        decisions = {key: dict(value) for key, value in self.decisions.items()}
        decisions[("node", "5376076429")]["source_website"] = (
            "https://bluebonnet.example/"
        )
        original = qualify_lead(
            {
                "name": "Bluebonnet Roofers",
                "osm_type": "node",
                "osm_id": "5376076429",
                "website": "https://bluebonnet.example/",
                "category": "roofing",
                "address": "3600 Bee Caves Road Austin TX 78746",
                "status": "SUCCESS",
                "performance_score": "40",
                "seo_score": "100",
                "accessibility_score": "100",
                "best_practices_score": "100",
                "largest_contentful_paint": "1 s",
                "total_blocking_time": "100 ms",
            },
            [],
            [],
        )
        original["verification_status"] = "NEEDS_REVIEW"
        original["website_status"] = "UNKNOWN"
        original["qualification_score"] = 5
        rows = [original]
        rows[0] = apply_manual_decision(rows[0], decisions)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["agency_prospect_status"], "EXCLUDED")
        self.assertEqual(rows[0]["website_status"], "UNKNOWN")
        self.assertEqual(rows[0]["verification_status"], "NEEDS_REVIEW")
        self.assertEqual(rows[0]["qualification_score"], 5)

    def test_review_queue_only_keeps_unresolved_manual_actions(self):
        self.assertFalse(requires_manual_action({
            "verification_status": "NEEDS_REVIEW",
            "manual_decision": "KEEP",
        }))
        self.assertTrue(requires_manual_action({
            "verification_status": "AUTO_VERIFIED",
            "manual_decision": "MANUAL_REVIEW",
        }))
        self.assertFalse(requires_manual_action({
            "verification_status": "NEEDS_REVIEW",
            "manual_decision": "REJECT_AS_LEAD",
        }))
        self.assertTrue(requires_manual_action({
            "verification_status": "UNKNOWN",
            "manual_decision_match_status": "IDENTITY_MISSING",
        }))

    def test_lighthouse_loader_carries_business_metadata_and_osm_identity(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            businesses_file = Path(temp_dir) / "businesses.csv"
            businesses_file.write_text(
                "name,website,category,address,osm_type,osm_id\n"
                "Sample HVAC,https://example.com,hvac,123 Main St,node,12345\n",
                encoding="utf-8",
            )
            with patch("lead_engine.src.lighthouse_audit.INPUT_FILE", businesses_file):
                loaded = load_businesses()

        self.assertEqual(loaded[0]["category"], "hvac")
        self.assertEqual(loaded[0]["address"], "123 Main St")
        self.assertEqual(loaded[0]["osm_type"], "node")
        self.assertEqual(loaded[0]["osm_id"], "12345")

    def test_lighthouse_result_rows_preserve_business_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            businesses_file = Path(temp_dir) / "businesses.csv"
            businesses_file.write_text(
                "name,website,category,address,osm_type,osm_id\n"
                "Sample HVAC,https://example.com,hvac,123 Main St,node,12345\n",
                encoding="utf-8",
            )
            with (
                patch("lead_engine.src.lighthouse_audit.INPUT_FILE", businesses_file),
                patch("lead_engine.src.lighthouse_audit.CHROME_PATH", Path(temp_dir)),
                patch("lead_engine.src.lighthouse_audit.run_lighthouse", return_value={}),
                patch("lead_engine.src.lighthouse_audit.save_csv") as save_csv,
            ):
                lighthouse_main()

        result_row = save_csv.call_args_list[0].args[2][0]
        self.assertTrue({"category", "address", "osm_type", "osm_id"}.issubset(RESULT_FIELDS))
        self.assertEqual(
            (result_row["category"], result_row["address"]),
            ("hvac", "123 Main St"),
        )
        self.assertEqual(
            (result_row["osm_type"], result_row["osm_id"]),
            ("node", "12345"),
        )

    def test_lighthouse_issue_and_opportunity_rows_carry_osm_identity(self):
        business = {
            "name": "Sample HVAC",
            "website": "https://example.com/",
            "category": "roofing",
            "address": "456 Oak Ave",
            "osm_type": "way",
            "osm_id": "584933755",
        }
        report = {
            "categories": {
                "accessibility": {
                    "title": "Accessibility",
                    "auditRefs": [{"id": "color-contrast"}],
                },
                "performance": {
                    "title": "Performance",
                    "auditRefs": [{"id": "unused-javascript"}],
                },
            },
            "audits": {
                "color-contrast": {
                    "scoreDisplayMode": "binary",
                    "score": 0,
                    "title": "Insufficient color contrast",
                },
                "unused-javascript": {
                    "scoreDisplayMode": "metricSavings",
                    "score": 0,
                    "title": "Reduce unused JavaScript",
                    "details": {"overallSavingsBytes": 120000},
                },
            },
        }
        issues = extract_issues(report, business, "run-test")
        opportunities = extract_opportunities(report, business, "run-test")

        self.assertEqual((issues[0]["osm_type"], issues[0]["osm_id"]), ("way", "584933755"))
        self.assertEqual(
            (opportunities[0]["osm_type"], opportunities[0]["osm_id"]),
            ("way", "584933755"),
        )
        self.assertEqual((issues[0]["category"], issues[0]["audit_category"]), ("roofing", "Accessibility"))
        self.assertEqual(issues[0]["address"], "456 Oak Ave")
        self.assertEqual(
            (opportunities[0]["category"], opportunities[0]["audit_category"]),
            ("roofing", "Performance"),
        )
        self.assertIn("audit_category", ISSUE_FIELDS)
        self.assertIn("audit_category", OPPORTUNITY_FIELDS)

    def test_empty_evidence_refs_load_as_empty_list(self):
        self.assertEqual(
            self.decisions[("node", "5376076429")]["evidence_refs"],
            [],
        )
        self.assertEqual(
            self.decisions[("way", "584933755")]["evidence_refs"],
            [],
        )

    def test_ledger_rejects_duplicate_osm_key(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            duplicate_path = Path(temp_dir) / "duplicate.csv"
            with LEDGER_FILE.open(encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source)
                rows = list(reader)
                fields = reader.fieldnames
            duplicate_key_row = dict(rows[0])
            duplicate_key_row["decision_id"] = "duplicate-decision-id"
            rows.append(duplicate_key_row)
            with duplicate_path.open("w", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)

            with self.assertRaisesRegex(ValueError, "Multiple manual decisions"):
                load_manual_decisions(duplicate_path)

    def test_automated_verifier_decision_remains_independent(self):
        business = {
            "name": "Austin Air Conditioning & Repair",
            "category": "hvac",
            "address": "1505 West 6th Street Austin TX 78703",
            "website": "https://acrepair.example/",
            "osm_type": "node",
            "osm_id": "3857696302",
        }
        automated = make_decision(
            business,
            [{"status": "ERROR", "error": "DNS unavailable"}],
            [business],
        )
        overlaid = apply_manual_decision(automated, self.decisions)
        self.assertEqual(automated["verification_status"], "NEEDS_REVIEW")
        self.assertEqual(overlaid["verification_status"], "NEEDS_REVIEW")
        self.assertEqual(overlaid["manual_decision"], "MANUAL_REVIEW")


if __name__ == "__main__":
    unittest.main()