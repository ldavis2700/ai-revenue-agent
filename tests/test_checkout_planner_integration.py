"""Offline regression: real planner and fulfillment reader, synthetic SQLite only."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from scripts.setup_fulfillment import record_delivery

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://pay.example.test/checkout'
EMAIL = 'synthetic@example.test'
LEAD = 'fixture-opaque-001'
STAMP = '2020-01-01T00:00:00+00:00'
EVENT = 'fixture-payment-not-real'


class CheckoutPlannerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'synthetic.sqlite'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript('''
            CREATE TABLE leads (id TEXT PRIMARY KEY, company TEXT, email TEXT,
                contact_allowed INTEGER, outreach_subject TEXT, outreach_body TEXT);
            CREATE TABLE events (lead_id TEXT, event_type TEXT, created_at TEXT, metadata TEXT);
            CREATE TABLE payment_events (processor_event_id TEXT PRIMARY KEY, lead_id TEXT,
                processor TEXT, amount REAL, created_at TEXT);
        ''')
        self.db.execute('INSERT INTO leads VALUES (?,?,?,?,?,?)',
                        (LEAD, 'Synthetic fixture', EMAIL, 1, 'fixture', 'fixture'))
        self.db.commit()

    def event(self, kind, metadata=None):
        self.db.execute('INSERT INTO events VALUES (?,?,?,?)',
                        (LEAD, kind, STAMP, json.dumps(metadata or {})))
        self.db.commit()

    def sale(self, delivered=False):
        # A fake processor-shaped row lives ONLY in this disposable database.
        self.db.execute('INSERT INTO payment_events VALUES (?,?,?,?,?)',
                        (EVENT, LEAD, 'stripe', 100, STAMP))
        self.event('sale', {'processor_event_id': EVENT})
        if delivered:
            record_delivery(self.db, LEAD, EVENT, 'a' * 64,
                            'https://receipt.example.test/fixture', STAMP)

    def plan(self, setup=BASE + '?ref={lead_id}', managed=BASE + '?ref={lead_id}', **flags):
        env = {'PATH': os.defpath, 'REVENUE_DB_PATH': str(self.path),
               'CHECKOUT_URL_TEMPLATE': setup, 'MANAGED_CHECKOUT_URL_TEMPLATE': managed,
               'OFFER_PRICE': '100', 'MANAGED_MONTHLY_PRICE': '99',
               'DELIVERY_ENABLED': 'true', 'REVENUE_AGENT_EXECUTION_ENABLED': 'true',
               'REVENUE_AGENT_KILL_SWITCH': 'false', **flags}
        completed = subprocess.run([sys.executable, '-m', 'scripts.next_actions'],
                                   cwd=ROOT, env=env, capture_output=True, text=True,
                                   check=True, timeout=10)
        result = json.loads(completed.stdout)
        self.assertEqual(result['count'], len(result['actions']))
        return result['actions']

    def test_setup_unsafe_template_falls_back(self):
        self.event('affirmative_purchase_intent')
        action, = self.plan(setup=BASE + '?email={email}')
        self.assertEqual(action['action'], 'human_close')
        self.assertIsNone(action['checkout_url'])

    def test_setup_safe_template_and_each_execution_gate(self):
        self.event('affirmative_purchase_intent')
        action, = self.plan()
        self.assertEqual(action['action'], 'send_checkout')
        self.assertEqual(action['checkout_url'], BASE + '?ref=' + LEAD)
        self.assertNotIn(EMAIL, action['checkout_url'])
        self.assertEqual(action['amount'], 100)
        for flags in ({'DELIVERY_ENABLED': 'false'},
                      {'REVENUE_AGENT_EXECUTION_ENABLED': 'false'},
                      {'REVENUE_AGENT_KILL_SWITCH': 'true'}):
            with self.subTest(flags=flags):
                action, = self.plan(**flags)
                self.assertEqual(action['action'], 'human_close')
                self.assertIsNone(action['checkout_url'])

    def test_managed_unsafe_template_after_receipt(self):
        self.sale(delivered=True)
        self.event('managed_plan_interested')
        action, = self.plan(managed=BASE + '?email={email}')
        self.assertEqual(action['action'], 'human_close_managed')
        self.assertIsNone(action['checkout_url'])

    def test_managed_safe_template_after_receipt(self):
        self.sale(delivered=True)
        self.event('managed_plan_interested')
        action, = self.plan()
        self.assertEqual(action['action'], 'send_managed_checkout')
        self.assertEqual(action['checkout_url'], BASE + '?ref=' + LEAD)
        self.assertNotIn(EMAIL, action['checkout_url'])
        self.assertEqual(action['amount'], 99)
        self.assertEqual(action['billing'], 'monthly')

    def test_unfulfilled_sale_precedes_managed_interest_and_opt_out(self):
        self.sale()
        self.event('managed_plan_interested')
        self.event('opt_out')
        action, = self.plan()
        self.assertEqual(action['action'], 'fulfill_setup')
        self.assertIs(action['external_action_allowed'], False)
        self.assertNotIn('checkout_url', action)

    def test_generic_reply_does_not_authorize_checkout(self):
        self.event('interested')
        action, = self.plan()
        self.assertEqual(action['action'], 'review_reply')
        self.assertNotIn('checkout_url', action)

    def test_previous_checkout_suppresses_setup(self):
        self.event('affirmative_purchase_intent')
        self.event('checkout_sent')
        self.assertEqual(self.plan(), [])

    def test_opt_out_suppresses_setup(self):
        self.event('affirmative_purchase_intent')
        self.event('opt_out')
        self.assertEqual(self.plan(), [])

    def test_managed_execution_gates_after_receipt(self):
        self.sale(delivered=True)
        self.event('managed_plan_interested')
        for flags in ({'DELIVERY_ENABLED': 'false'},
                      {'REVENUE_AGENT_EXECUTION_ENABLED': 'false'},
                      {'REVENUE_AGENT_KILL_SWITCH': 'true'}):
            with self.subTest(flags=flags):
                action, = self.plan(**flags)
                self.assertEqual(action['action'], 'human_close_managed')
                self.assertIsNone(action['checkout_url'])

    def test_refund_suppresses_managed_offer(self):
        self.sale(delivered=True)
        self.event('managed_plan_interested')
        self.event('refund')
        self.assertEqual(self.plan(), [])
