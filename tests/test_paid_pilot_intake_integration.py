"""Synthetic, offline checks for the paid-first planner/intake boundary."""
import unittest
from datetime import datetime, timezone

from scripts import opportunity_intake
from scripts.paid_pilot_economics import draft_intake_cost_fields, plan_pilot

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
COSTS = dict(price_cents=30000, fee_bps=1500, fixed_fee_cents=0,
             tools_cents=500, usage_minutes=0, usage_cents_per_minute=0,
             hourly_labor_cents=3000, delivery_minutes=120,
             acquisition_minutes=30, revision_minutes=20,
             support_minutes=10, reserve_cents=0)


def synthetic_candidate():
    # Gross contract and estimated payout after platform fee are separate.
    # Neither is an actual payment, and no submission is authorized.
    return dict(source="synthetic-test", external_id="offline-pilot-1",
                title="Fictional bounded workflow pilot",
                observed_at=NOW.isoformat(), payout_cents=30000,
                currency="USD", effort_hours=3, time_to_cash_days=7,
                buyer_intent=0.8, win_probability=0.5,
                execution_confidence=0.9, payment_risk=0.2,
                reuse_value=0.5, recurring_value=0.2,
                payment_rail_clear=True, platform_allows_automation=True,
                authenticated_channel=True)


class PaidPilotIntakeIntegrationTests(unittest.TestCase):
    def test_projected_fee_counted_once_and_no_submission_authority(self):
        raw = synthetic_candidate()
        fields = draft_intake_cost_fields(raw, **COSTS)
        self.assertNotIn("contract_value_cents", raw)
        item = opportunity_intake.normalize({**raw, **fields}, now=NOW)
        plan = plan_pilot(**COSTS)
        self.assertEqual(item["contract_value_cents"], 30000)
        self.assertEqual(item["payout_cents"], 30000)
        self.assertEqual(item["estimated_net_payout_cents"], 25500)
        self.assertEqual(item["unit_economics"]["projected_contribution_cents"],
                         plan["projected_contribution_cents"])
        self.assertEqual(item["unit_economics"]["projected_contribution_cents"], 16000)
        self.assertEqual(item["unit_economics"]["evidence_status"],
                         "projected_not_collected")
        self.assertEqual(opportunity_intake.action_mode(item), "prepare_only")
        self.assertFalse(item["submission_authorized"])

    def test_expected_value_uses_contribution_not_net_payout(self):
        raw = synthetic_candidate()
        low = opportunity_intake.normalize(
            {**raw, **draft_intake_cost_fields(raw, **COSTS)}, now=NOW)
        expensive = dict(COSTS, tools_cents=15500)
        high = opportunity_intake.normalize(
            {**raw, **draft_intake_cost_fields(raw, **expensive)}, now=NOW)
        self.assertEqual(low["estimated_net_payout_cents"],
                         high["estimated_net_payout_cents"])
        self.assertEqual(high["unit_economics"]["projected_contribution_cents"], 1000)
        _, low_components = opportunity_intake.score(low)
        _, high_components = opportunity_intake.score(high)
        self.assertEqual(low_components["expected_value"], 2.13)
        self.assertEqual(high_components["expected_value"], 0.13)
        self.assertEqual(opportunity_intake.action_mode(low), "prepare_only")
        self.assertEqual(opportunity_intake.action_mode(high), "prepare_only")

    def test_legacy_payout_ranking_is_preserved(self):
        item = opportunity_intake.normalize(synthetic_candidate(), now=NOW)
        self.assertNotIn("estimated_net_payout_cents", item)
        _, components = opportunity_intake.score(item)
        self.assertEqual(components["expected_value"], 4.0)

    def test_unprofitable_pilot_is_rejected_by_real_screen(self):
        raw = synthetic_candidate()
        costs = dict(COSTS, tools_cents=30000)
        fields = draft_intake_cost_fields(raw, **costs)
        item = opportunity_intake.normalize({**raw, **fields}, now=NOW)
        self.assertEqual(opportunity_intake.screen(item),
                         (False, "non_positive_projected_margin"))

    def test_existing_conflicting_gross_price_cannot_be_overwritten(self):
        raw = dict(synthetic_candidate(), contract_value_cents=29999)
        with self.assertRaisesRegex(ValueError, "contract_value_cents_conflict"):
            draft_intake_cost_fields(raw, **COSTS)
        self.assertEqual(raw["contract_value_cents"], 29999)

    def test_net_amount_cannot_replace_gross_authorization_ceiling(self):
        raw = dict(synthetic_candidate(), payout_cents=25500)
        with self.assertRaisesRegex(ValueError, "^payout_cents_conflict$"):
            draft_intake_cost_fields(raw, **COSTS)
        self.assertEqual(raw["payout_cents"], 25500)

    def test_payment_rail_gate_survives_cost_enrichment(self):
        raw = dict(synthetic_candidate(), payment_rail_clear=False)
        item = opportunity_intake.normalize(
            {**raw, **draft_intake_cost_fields(raw, **COSTS)}, now=NOW)
        self.assertEqual(opportunity_intake.screen(item), (False, "payment_rail_unclear"))
        self.assertEqual(opportunity_intake.action_mode(item), "prepare_only")


if __name__ == "__main__":
    unittest.main()
