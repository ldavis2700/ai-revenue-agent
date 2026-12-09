import unittest
from scripts.paid_pilot_economics import draft_intake_cost_fields, plan_pilot


class IntakeCostFieldsTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(price_cents=30000, fee_bps=1500, fixed_fee_cents=0,
                         tools_cents=500, usage_minutes=0, usage_cents_per_minute=0,
                         hourly_labor_cents=3000, delivery_minutes=120,
                         acquisition_minutes=30, revision_minutes=20,
                         support_minutes=10, reserve_cents=0)

    def test_intake_fields_and_total(self):
        f = draft_intake_cost_fields({}, **self.base)
        self.assertEqual(f, dict(contract_value_cents=30000,
                                delivery_cost_cents=12500, inference_cost_cents=0,
                                cac_cents=1500, human_operating_hours=3.0,
                                estimated_net_payout_cents=25500))
        self.assertEqual(f['contract_value_cents'] - sum(f[k] for k in
                         ('delivery_cost_cents', 'inference_cost_cents', 'cac_cents')),
                         plan_pilot(**self.base)['projected_contribution_cents'])

    def test_no_overwrite_or_double_count(self):
        existing = dict(delivery_cost_cents=12500, submission_authorized=False)
        snapshot = existing.copy()
        self.assertEqual(draft_intake_cost_fields(existing, **self.base)['delivery_cost_cents'], 12500)
        self.assertEqual(existing, snapshot)
        for key, value in (('delivery_cost_cents', 13000), ('cac_cents', 0),
                           ('contract_value_cents', 10000), ('human_operating_hours', 2),
                           ('inference_cost_cents', False)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                draft_intake_cost_fields({key: value}, **self.base)

    def test_time_bounds(self):
        zero = self.base | dict(delivery_minutes=0, acquisition_minutes=0,
                                revision_minutes=0, support_minutes=0)
        for minutes in (0, 600001):
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                draft_intake_cost_fields({}, **(zero | dict(delivery_minutes=minutes)))
        for minutes in (1, 600000):
            self.assertEqual(draft_intake_cost_fields({}, **(zero | dict(delivery_minutes=minutes)))
                             ['human_operating_hours'], minutes / 60)

    def test_no_execution_fields(self):
        f = draft_intake_cost_fields({'submission_authorized': True}, **self.base)
        self.assertNotIn('submission_authorized', f)
        self.assertNotIn('payment_receipt_id', f)
        self.assertNotIn('net_collected_cents', f)
        with self.assertRaises(ValueError):
            draft_intake_cost_fields(None, **self.base)

    def test_estimated_payout_must_match_net_of_fees(self):
        existing = {'payout_cents': 30000, 'estimated_net_payout_cents': 25500}
        self.assertEqual(draft_intake_cost_fields(existing, **self.base)
                         ['estimated_net_payout_cents'], 25500)
        self.assertEqual(existing, {'payout_cents': 30000, 'estimated_net_payout_cents': 25500})
        for payout in (25500, 29999, 30001, True, 30000.0, None):
            with self.subTest(payout=payout), self.assertRaisesRegex(
                    ValueError, '^payout_cents_conflict$'):
                draft_intake_cost_fields({'payout_cents': payout}, **self.base)
        for payout in (30000, 25499, 25501, True, 25500.0, None):
            with self.subTest(payout=payout), self.assertRaisesRegex(
                    ValueError, 'estimated_net_payout_cents_conflict'):
                draft_intake_cost_fields({'estimated_net_payout_cents': payout}, **self.base)
        self.assertEqual(draft_intake_cost_fields(
            {'payout_cents': 30000, 'estimated_net_payout_cents': 25385},
            **(self.base | {'fixed_fee_cents': 115}))['delivery_cost_cents'], 12615)

    def test_normalized_projection_remains_distinct_from_payout(self):
        # Exercise the actual intake normalizer, not a duplicate formula.
        # This is a planning fixture, not evidence of a buyer or funding.
        from datetime import datetime, timedelta, timezone
        from scripts import opportunity_intake

        now = datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)
        payload = {
            "source": "permitted-marketplace",
            "external_id": "synthetic-paid-pilot",
            "url": "https://example.com/jobs/synthetic-paid-pilot",
            "title": "Synthetic workflow pilot",
            "observed_at": (now - timedelta(hours=1)).isoformat(),
            "expires_at": (now + timedelta(days=7)).isoformat(),
            "payout_cents": 30000,
            "currency": "usd",
            "effort_hours": 3,
            "time_to_cash_days": 7,
            "buyer_intent": 0.9,
            "win_probability": 0.7,
            "execution_confidence": 0.95,
            "payment_risk": 0.1,
            "reuse_value": 0.8,
            "recurring_value": 0.4,
            "payment_rail_clear": True,
        }
        original = payload.copy()
        fields = draft_intake_cost_fields(payload, **self.base)
        normalized = opportunity_intake.normalize(payload | fields, now=now)
        self.assertEqual(payload, original)
        self.assertEqual(normalized["payout_cents"], 30000)
        self.assertEqual(normalized["estimated_net_payout_cents"], 25500)
        legacy = opportunity_intake.normalize(payload, now=now)
        self.assertNotIn("estimated_net_payout_cents", legacy)
        self.assertLess(opportunity_intake.score(normalized)[1]["expected_value"],
                        opportunity_intake.score(legacy)[1]["expected_value"])
        for net in (30001, -1, 25500.5, True):
            with self.subTest(net=net), self.assertRaises(ValueError):
                opportunity_intake.normalize(payload | {"estimated_net_payout_cents": net}, now=now)
        self.assertEqual(normalized["contract_value_cents"], 30000)
        self.assertEqual(normalized["unit_economics"]["projected_contribution_cents"], 16000)
        self.assertEqual(normalized["unit_economics"]["evidence_status"], "projected_not_collected")
        self.assertEqual(normalized["human_operating_hours"], 3)
        self.assertNotIn("net_collected_cents", fields)
        self.assertNotIn("submission_authorized", fields)
