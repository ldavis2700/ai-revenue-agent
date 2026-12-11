import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'checkout_link.py'


class CheckoutGuard(unittest.TestCase):
    def invoke(self, amount='100', **overrides):
        env = {**os.environ, 'CHECKOUT_URL_TEMPLATE': 'https://example.invalid/pay?amount={amount}',
               'DELIVERY_ENABLED': 'true', 'REVENUE_AGENT_EXECUTION_ENABLED': 'true',
               'REVENUE_AGENT_KILL_SWITCH': 'false', **overrides}
        return json.loads(subprocess.check_output(
            [sys.executable, str(SCRIPT), 'synthetic', '--amount='+amount], env=env, text=True))

    def test_positive(self):
        result = self.invoke('100.5')
        self.assertTrue(result['ready'])
        self.assertEqual(result['amount'], 100.5)
        self.assertTrue(result['checkout_url'].endswith('100.50'))

    def test_nonfinite(self):
        for amount in ('NaN', 'Infinity', '-Infinity'):
            with self.subTest(amount=amount):
                self.assertFalse(self.invoke(amount)['ready'])

    def test_invalid(self):
        for amount in ('0', '-1', '0.001', '1.999', 'abc', '100000000', '1e999999'):
            with self.subTest(amount=amount):
                self.assertFalse(self.invoke(amount)['ready'])

    def test_paused(self):
        for flag, value in [('DELIVERY_ENABLED', 'false'), ('REVENUE_AGENT_EXECUTION_ENABLED', 'false'),
                            ('REVENUE_AGENT_KILL_SWITCH', 'true'), ('REVENUE_AGENT_KILL_SWITCH', 'unknown')]:
            with self.subTest(flag=flag, value=value):
                self.assertFalse(self.invoke(**{flag: value})['ready'])

    def test_routing_kill_switch(self):
        from unittest.mock import patch
        from scripts.next_actions import checkout_url

        lead = {'id': 'synthetic', 'email': ''}
        template = 'https://example.invalid/pay?amount={amount}'
        enabled = {'DELIVERY_ENABLED': 'true',
                   'REVENUE_AGENT_EXECUTION_ENABLED': 'true'}
        for flag in ('true', 'unknown', '', '0', 'yes'):
            with self.subTest(flag=flag), patch.dict(os.environ, {
                    **enabled, 'REVENUE_AGENT_KILL_SWITCH': flag}):
                self.assertIsNone(checkout_url(lead, template, '100', 'Synthetic'))
        with patch.dict(os.environ, {**enabled, 'REVENUE_AGENT_KILL_SWITCH': ' false '}):
            self.assertEqual(checkout_url(lead, template, '100', 'Synthetic'),
                             'https://example.invalid/pay?amount=100.00')

    def test_routing_amount_template_parity(self):
        from unittest.mock import patch
        from scripts.next_actions import checkout_url

        lead = {'id': 'synthetic', 'email': ''}
        template = 'https://example.invalid/pay?amount={amount}'
        enabled = {'DELIVERY_ENABLED': 'true',
                   'REVENUE_AGENT_EXECUTION_ENABLED': 'true',
                   'REVENUE_AGENT_KILL_SWITCH': 'false'}
        with patch.dict(os.environ, enabled):
            for amount in ('NaN', 'Infinity', '0', '-1', '0.001', 'abc', '100000000'):
                with self.subTest(amount=amount):
                    self.assertIsNone(checkout_url(lead, template, amount, 'Synthetic'))
            for bad in ('http://example.invalid/pay', 'https://{lead_id}.example.invalid/pay',
                        'https://example.invalid/pay?x={unknown}',
                        'https://example.invalid/pay?x={email.__class__}',
                        'https://user:secret@example.invalid/pay'):
                with self.subTest(template=bad):
                    self.assertIsNone(checkout_url(lead, bad, '100', 'Synthetic'))
            for amount in ('100', '100.5', '0.01'):
                with self.subTest(valid_amount=amount):
                    self.assertEqual(checkout_url(lead, template, amount, 'Synthetic'),
                                     self.invoke(amount)['checkout_url'])

    def test_invalid_template(self):
        for template in ('http://example.invalid/pay', '//example.invalid/pay',
                         'javascript:alert(1)', 'https:///pay',
                         'https://user:secret@example.invalid/pay', 'https://{lead_id}.example.invalid/pay',
                         'https://example.invalid:bad/pay', 'https://example.invalid/pay?x={unknown}',
                         'https://example.invalid/pay?x={email!r}', 'https://example.invalid/pay?x={amount:>20}',
                         'https://example.invalid/pay?x={', 'https://example.invalid/pay?x={email.__class__}',
                         'https://example.invalid/pay?x=one two', 'https://example.invalid\\@other.invalid/pay'):
            with self.subTest(template=template):
                self.assertEqual(self.invoke(CHECKOUT_URL_TEMPLATE=template),
                                 {'ready': False, 'reason': 'invalid_checkout_template'})

    def test_fixed_https_template(self):
        result = self.invoke(CHECKOUT_URL_TEMPLATE='https://example.invalid/static')
        self.assertTrue(result['ready'])
        self.assertEqual(result['checkout_url'], 'https://example.invalid/static')

    def test_missing_template(self):
        self.assertFalse(self.invoke(CHECKOUT_URL_TEMPLATE='')['ready'])

    def test_invalid_prices_do_not_abort_other_leads_or_emit_checkout(self):
        import sqlite3
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / 'synthetic.db'
            with sqlite3.connect(db) as conn:
                conn.executescript("""
                    CREATE TABLE leads (id TEXT, email TEXT, company TEXT,
                        contact_allowed INTEGER, outreach_subject TEXT, outreach_body TEXT);
                    CREATE TABLE events (lead_id TEXT, event_type TEXT,
                        created_at TEXT, metadata TEXT);
                    INSERT INTO leads VALUES
                        ('setup','setup@example.invalid','Synthetic A',1,'Hello','Preview'),
                        ('managed','managed@example.invalid','Synthetic B',1,'Hello','Preview'),
                        ('other','other@example.invalid','Synthetic C',1,'Hello','Preview'),
                        ('delivered','delivered@example.invalid','Synthetic D',1,'Hello','Preview'),
                        ('pending','pending@example.invalid','Synthetic E',1,'Hello','Preview');
                    INSERT INTO events VALUES
                        ('setup','affirmative_purchase_intent','2026-01-01T00:00:00Z','{}'),
                        ('managed','managed_plan_interested','2026-01-01T00:00:00Z','{}'),
                        ('delivered','sale','2026-01-01T00:00:00Z','{"processor_event_id":"evt_fixture_delivered"}'),
                        ('pending','sale','2026-01-01T00:00:00Z','{"processor_event_id":"evt_fixture_pending"}');
                    CREATE TABLE payment_events (processor_event_id TEXT, lead_id TEXT,
                        processor TEXT, amount REAL, created_at TEXT);
                    INSERT INTO payment_events VALUES
                        ('evt_fixture_delivered','delivered','stripe',100,'2026-01-01T00:00:00Z'),
                        ('evt_fixture_pending','pending','stripe',100,'2026-01-01T00:00:00Z');
                    CREATE TABLE setup_delivery_receipts (lead_id TEXT, processor_event_id TEXT,
                        artifact_sha256 TEXT, evidence_url TEXT, completed_at TEXT);
                    INSERT INTO setup_delivery_receipts VALUES
                        ('delivered','evt_fixture_delivered','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                         'https://example.invalid/synthetic-delivery','2026-01-01T00:01:00Z');
                """)
            for bad in ('abc', 'NaN', 'Infinity', '0', '-1', '0.001', '100000000'):
                with self.subTest(price=bad):
                    env = {**os.environ, 'REVENUE_DB_PATH': str(db),
                           'OFFER_PRICE': bad, 'MANAGED_MONTHLY_PRICE': bad,
                           'CHECKOUT_URL_TEMPLATE': 'https://example.invalid/setup?amount={amount}',
                           'MANAGED_CHECKOUT_URL_TEMPLATE': 'https://example.invalid/managed?amount={amount}',
                           'DELIVERY_ENABLED': 'true', 'REVENUE_AGENT_EXECUTION_ENABLED': 'true',
                           'REVENUE_AGENT_KILL_SWITCH': 'false'}
                    result = json.loads(subprocess.check_output(
                        [sys.executable, str(SCRIPT.with_name('next_actions.py'))],
                        env=env, text=True))
                    by_id = {a['lead_id']: a for a in result['actions']}
                    for key in ('setup', 'managed', 'delivered'):
                        action = by_id[key]
                        self.assertEqual(action['action'], 'review_reply')
                        self.assertFalse(action['external_action_allowed'])
                        self.assertNotIn('amount', action)
                        self.assertNotIn('checkout_url', action)
                    self.assertEqual(by_id['other']['action'], 'send_initial')
                    self.assertEqual(by_id['pending']['action'], 'fulfill_setup')
                    self.assertFalse(by_id['pending']['external_action_allowed'])
                    self.assertNotIn('checkout_url', by_id['pending'])
            # A valid price still produces the existing action types.
            env.update(OFFER_PRICE='100', MANAGED_MONTHLY_PRICE='99')
            result = json.loads(subprocess.check_output(
                [sys.executable, str(SCRIPT.with_name('next_actions.py'))], env=env, text=True))
            by_id = {a['lead_id']: a for a in result['actions']}
            self.assertEqual(by_id['setup']['action'], 'send_checkout')
            self.assertEqual(by_id['setup']['amount'], 100)
            self.assertEqual(by_id['managed']['action'], 'send_managed_checkout')
            self.assertEqual(by_id['managed']['amount'], 99)
            self.assertEqual(by_id['delivered']['action'], 'offer_optional_managed_plan')
            self.assertEqual(by_id['delivered']['amount'], 99)
            self.assertIn('$99.00/month', by_id['delivered']['body'])
            self.assertNotIn('checkout_url', by_id['delivered'])
            self.assertEqual(by_id['pending']['action'], 'fulfill_setup')
            self.assertFalse(by_id['pending']['external_action_allowed'])


if __name__ == '__main__':
    unittest.main()
