import unittest
from scripts.paid_pilot_economics import plan_pilot


class PilotEconomicsTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(price_cents=30000, fee_bps=1500, fixed_fee_cents=0,
                         tools_cents=500, usage_minutes=0, usage_cents_per_minute=0,
                         hourly_labor_cents=3000, delivery_minutes=120,
                         acquisition_minutes=30, revision_minutes=20,
                         support_minutes=10, reserve_cents=0)

    def assess(self, **changes):
        return plan_pilot(**(self.base | changes))

    def test_all_time_and_fees_counted(self):
        p = self.assess()
        self.assertEqual(p['total_labor_minutes'], 180)
        self.assertEqual(p['projected_contribution_cents'], 16000)
        self.assertEqual(p['cac_cents'], 1500)
        self.assertTrue(p['meets_50_percent_margin'])
        self.assertEqual(p['evidence_status'], 'projected_not_collected')
        self.assertEqual(p['execution_gate'], 'planning_only')

    def test_exact_margin_boundary(self):
        self.assertTrue(self.assess(delivery_minutes=140)['meets_50_percent_margin'])
        self.assertFalse(self.assess(delivery_minutes=141)['meets_50_percent_margin'])

    def test_negative_margin(self):
        self.assertFalse(self.assess(price_cents=10000)['positive_contribution'])

    def test_metered_cost_and_fixed_fee(self):
        p = self.assess(usage_minutes=300, usage_cents_per_minute=31, fixed_fee_cents=115)
        self.assertEqual(p['inference_cost_cents'], 9300)
        self.assertEqual(p['projected_contribution_cents'], 6585)

    def test_round_up_fractional_cent(self):
        p = self.assess(price_cents=101, fee_bps=1, hourly_labor_cents=1,
                        delivery_minutes=1, acquisition_minutes=1, revision_minutes=0,
                        support_minutes=0, tools_cents=0)
        self.assertEqual(p['total_projected_cost_cents'], 3)

    def test_invalid_inputs(self):
        for key in self.base:
            for value in (True, -1, 1.5, float('nan'), '1', 100_000_001):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.assess(**{key: value})
        for changes in (dict(price_cents=0), dict(fee_bps=10001)):
            with self.assertRaises(ValueError):
                self.assess(**changes)


if __name__ == '__main__':
    unittest.main()
