import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from scripts.assumable_mortgage_cycle import GATES, MODEL_ID, assess, cycle, screen
from scripts.business_model_intelligence import load_catalog, rank_models
from revenue_worker import STAGES

DAY = date(2026, 12, 20)
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)

def ref(**extra):
    return {"source_url": "https://example.org/synthetic", "source_date": DAY.isoformat(),
            "verified_by_authorized_operator": True, **extra}

def valid():
    r = {"parcel_id": "SYNTHETIC-PRIVATE-ID", "source_access_authorized": True,
         "loan_type": "VA", "purchase_price": 250000, "principal_balance": 220000,
         "annual_rate_percent": 3, "remaining_months": 300,
         "taxes_monthly": 250, "insurance_monthly": 150, "hoa_monthly": 50, "other_monthly": 0,
         "closing_costs": 4000, "assumption_fees": 1000, "repairs_reserve": 10000,
         "other_liabilities": 0, "verified_credits": 0, "verified_cash_budget": 50000,
         "supported_buyer_price": 320000, "holding_legal_costs": 5000,
         "buyer_margin": 20000, "risk_reserve": 5000,
         "closed_comps": [ref(comp_id="A", sold_price=320000), ref(comp_id="B", sold_price=325000)]}
    for name in ("listing", "servicer_approval", "loan_terms", "seller_release",
                 "va_entitlement", "title_and_assignment", "buyer", "buyer_price", "cash_budget"):
        r[name + "_evidence"] = ref()
    return r

def payload(records=None):
    return {"jurisdiction": "US-CA", "authorized_research_input": True,
            "jurisdiction_clearance": dict.fromkeys(GATES, True),
            "clearance_references": {k: ref(jurisdiction="US-CA", professional_review_attested=True) for k in GATES},
            "records": [valid()] if records is None else records}

class AssumableResearchTests(unittest.TestCase):
    def test_economics_not_free(self):
        reasons, economics = assess(valid(), dict.fromkeys(GATES, True), DAY)
        self.assertEqual(reasons, [])
        self.assertEqual(economics["cash_required"], 45000)
        self.assertAlmostEqual(economics["monthly_all_in"], 1493.26, places=2)
        self.assertEqual(economics["potential_pre_tax_spread"], 25000)

    def test_promotion_never_revenue_or_execution(self):
        summary = screen(payload(), DAY)
        self.assertEqual(summary["qualified"], 1)
        self.assertEqual(summary["collected_revenue"], 0)
        self.assertFalse(summary["external_actions_allowed"])
        self.assertNotIn("SYNTHETIC-PRIVATE-ID", json.dumps(summary))

    def test_gate_rejections(self):
        for key, bad, expected in (
            ("principal_balance", None, "financial_inputs_missing_or_invalid"),
            ("principal_balance", 1 << 4000, "financial_inputs_missing_or_invalid"),
            ("verified_cash_budget", 0, "cash_requirement_exceeds_budget"),
            ("servicer_approval_evidence", {}, "servicer_approval_unverified"),
            ("va_entitlement_evidence", {}, "va_entitlement_unverified"),
            ("buyer_evidence", {}, "buyer_unverified"),
            ("source_access_authorized", False, "listing_or_data_permission_unverified"),
            ("listing_evidence", ref(source_date="2026-01-01"), "listing_or_data_permission_unverified"),
            ("supported_buyer_price", 255000, "nonpositive_conservative_spread"),
            ("verified_credits", 50000, "credits_unverified"),
        ):
            with self.subTest(key=key):
                r = valid(); r[key] = bad
                summary = screen(payload([r]), DAY)
                self.assertEqual(summary["qualified"], 0)
                self.assertIn(expected, summary["reason_counts"])

    def test_missing_jurisdiction_review(self):
        p = payload(); p["clearance_references"] = {}
        self.assertEqual(screen(p, DAY)["state"], "jurisdiction_blocked")
        self.assertEqual(screen(p, DAY)["qualified"], 0)

    def test_duplicate_property_and_comps(self):
        duplicate = valid(); duplicate["parcel_id"] = "synthetic-private-id"
        self.assertEqual(screen(payload([valid(), duplicate]), DAY)["reason_counts"]["duplicate_property"], 1)
        r = valid(); r["closed_comps"][1]["comp_id"] = "A"
        self.assertEqual(screen(payload([r]), DAY)["qualified"], 0)

    def test_private_daily_ledger_and_unavailable_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp)/"db.sqlite")
            private = Path(tmp)/"input.json"
            private.write_text(json.dumps(payload())); private.chmod(0o600)
            self.assertEqual(cycle(db, str(private), NOW)["qualified"], 1)
            self.assertEqual(cycle(db, str(private), NOW)["qualified"], 1)
            self.assertEqual(cycle(db, None, NOW)["state"], "awaiting_authorized_property_data")
            private.chmod(0o644)
            self.assertEqual(cycle(db, str(private), NOW)["state"], "input_invalid_or_unavailable")
            with sqlite3.connect(db) as conn:
                rows = conn.execute("SELECT model_id, jurisdiction, report_json FROM model_research_daily").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(x[0] == MODEL_ID and "SYNTHETIC-PRIVATE-ID" not in x[2] for x in rows))

    def test_catalog_and_worker_wiring(self):
        ranked = rank_models(load_catalog()["models"], {"max_compliance_risk": 5})
        model = next(m for m in ranked if m["id"] == MODEL_ID)
        self.assertFalse(model["eligible"])
        self.assertEqual(STAGES[0][0], "execute_authorized_inbound")
        self.assertIn((MODEL_ID, "scripts/assumable_mortgage_cycle.py"), STAGES)
