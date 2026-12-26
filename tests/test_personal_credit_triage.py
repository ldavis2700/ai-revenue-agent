"""Smoke tests for personal credit triage (fictional data only)."""
import unittest
from scripts.personal_credit_triage import triage


class CreditTriageTests(unittest.TestCase):
    def test_flags_urgent_past_due_and_high_utilization(self):
        output = triage({"report_date": "2026-01-01",
            "accounts": [{"status": "Open", "balance": 95,
                          "credit_limit": 100, "past_due_amount": 15}]})
        reasons = {item["reason"] for item in output["findings"]}
        self.assertIn("reported_past_due", reasons)
        self.assertIn("high_individual_utilization", reasons)
        self.assertIn("payment", output["requires_owner_approval"])

    def test_flags_utilization_above_thirty_percent(self):
        output = triage({"accounts": [{"status": "Open", "balance": 188,
                                      "credit_limit": 300}]})
        self.assertIn("high_individual_utilization",
                      {item["reason"] for item in output["findings"]})

    def test_detects_charge_off_in_payment_history(self):
        output = triage({"accounts": [{"status": "Closed",
            "payment_statuses": [{"period": "2026-12", "status": "Charge off"}]}]})
        self.assertEqual([item["reason"] for item in output["findings"]],
                         ["charge_off_review"])

    def test_no_personal_identifiers_in_output(self):
        result = triage({"accounts": [{"creditor_name": "FICTIONAL CREDIT",
            "account_number": "123456", "status": "Closed",
            "charge_off": True}], "collections": [{}]})
        text = str(result)
        self.assertNotIn("FICTIONAL CREDIT", text)
        self.assertNotIn("123456", text)
        self.assertIn("collection_verification", text)

    def test_charge_off_status_requires_explicit_wording(self):
        for status in ("Discharged", "Service charge"):
            with self.subTest(status=status):
                self.assertFalse(triage({"accounts": [{"status": status}]})["findings"])
        for status in ("Charged off", "CHARGE-OFF", "Closed: charged_off"):
            with self.subTest(status=status):
                findings = triage({"accounts": [{"status": status}]})["findings"]
                self.assertEqual([item["reason"] for item in findings], ["charge_off_review"])

    def test_report_date_only_emits_a_valid_date(self):
        self.assertEqual(triage({"report_date": "2024-02-29"})["report_date"], "2024-02-29")
        for value in ("FICTIONAL PRIVATE NOTE", "2025-02-29", None, {}):
            with self.subTest(value=value):
                self.assertEqual(triage({"report_date": value})["report_date"], "unknown")

    def test_missing_limit_is_not_utilization(self):
        output = triage({"accounts": [{"balance": 200, "credit_limit": None}]})
        self.assertFalse(output["findings"])

    def test_malformed_report_collections_are_reported_not_crashed(self):
        output = triage({"accounts": None, "collections": "not-a-list"})
        self.assertEqual(output["findings"], [])
        self.assertEqual(set(output["input_warnings"]),
                         {"accounts_not_a_list", "collections_not_a_list"})

    def test_non_object_rows_are_skipped_and_reported(self):
        output = triage({"accounts": [None, {"status": "Open", "past_due_amount": 10}],
                         "collections": [None, {}]})
        self.assertIn("non_object_account_row_skipped", output["input_warnings"])
        self.assertIn("non_object_collection_row_skipped", output["input_warnings"])
        self.assertEqual(output["findings"][0]["reason"], "reported_past_due")
        self.assertEqual(output["findings"][1]["count"], 1)


if __name__ == "__main__":
    unittest.main()
