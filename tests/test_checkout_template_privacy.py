import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

from scripts import checkout_link, next_actions
from scripts.checkout_privacy import render_checkout_template

BASE = 'https://pay.example.test/checkout'
FLAGS = {'DELIVERY_ENABLED': 'true', 'REVENUE_AGENT_EXECUTION_ENABLED': 'true',
         'REVENUE_AGENT_KILL_SWITCH': 'false'}
LEAD = {'id': 'opaque/id', 'email': 'synthetic@example.test'}


class CheckoutPrivacyTests(unittest.TestCase):
    def test_legacy_non_email_templates(self):
        for template, expected in [
            (BASE, BASE),
            (BASE + '?lead={lead_id}', BASE + '?lead=opaque%2Fid'),
            (BASE + '?amount={amount}&offer={offer}', BASE + '?amount=100&offer=Customer%20Response'),
        ]:
            with self.subTest(template=template):
                self.assertEqual(render_checkout_template(template, LEAD['id'], '100', 'Customer Response'), expected)

    def test_unsafe_templates(self):
        for template in [
            BASE + '?email={email}', BASE + '?email={email!s}',
            BASE + '?x={lead_id:{email}}', BASE + '?x={lead_id.__class__}',
            BASE + '?x={lead_id[0]}', BASE + '?x={}', BASE + '?x={unknown}',
            BASE + '?x={lead_id!r}', BASE + '?x={lead_id:>20}',
            BASE + '?x={', BASE + '?x=}', BASE + '\n', BASE + '#fragment',
            'http://pay.example.test/', 'https://user@pay.example.test/', 'https://', '', None,
        ]:
            with self.subTest(template=template):
                self.assertIsNone(render_checkout_template(template, LEAD['id'], '100', 'Customer Response'))

    def test_static_authority_and_valid_port(self):
        for template in [
            'https://{lead_id}.example.test/pay',
            'https://{amount}.example.test/pay',
            'https://pay.example.test:bad/pay',
            'https://pay.example.test:65536/pay',
            'https://pay.example.test\\other.test/pay',
            'https://pay.example.test:/pay',
            'https://pay.example.test:0/pay',
            'https://pay%2eexample.test/pay',
        ]:
            with self.subTest(template=template):
                self.assertIsNone(render_checkout_template(template, LEAD['id'], '100', 'Setup'))
        valid = 'https://pay.example.test:443/pay'
        self.assertEqual(render_checkout_template(valid, LEAD['id'], '100', 'Setup'), valid)

    def test_imported_reference_shape(self):
        template = BASE + '?lead={lead_id}'
        for ref in ['synthetic@example.test', 'synthetic%40example.test',
                    'synthetic%2540example.test', 'a b', 'a\nb', '', None,
                    'x' * 201, 123, 'a?b', 'a#b']:
            with self.subTest(ref=ref):
                self.assertIsNone(render_checkout_template(template, ref, '100', 'Setup'))
        for ref in ['opaque/id', 'a123b456c789d012',
                    '11b11111-2222-4333-8444-555555555555', 'x_y.z~1']:
            with self.subTest(ref=ref):
                self.assertIsNotNone(render_checkout_template(template, ref, '100', 'Setup'))
        self.assertEqual(render_checkout_template(BASE, 'synthetic@example.test', '100', 'Setup'), BASE)

    def test_planner_setup_and_managed_use_same_gate(self):
        with patch.dict(os.environ, FLAGS, clear=True):
            for amount, offer in [('100', 'Setup'), ('99', 'Managed')]:
                with self.subTest(offer=offer):
                    self.assertIsNone(next_actions.checkout_url(LEAD, BASE + '?email={email}', amount, offer))
                    self.assertEqual(next_actions.checkout_url(LEAD, BASE + '?lead={lead_id}', amount, offer),
                                     BASE + '?lead=opaque%2Fid')

    def test_cli_email_template_fails_closed(self):
        with patch.dict(os.environ, {**FLAGS, 'CHECKOUT_URL_TEMPLATE': BASE + '?email={email}'}, clear=True):
            with patch('sys.argv', ['checkout_link.py', LEAD['id'], '--email', LEAD['email']]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    checkout_link.main()
        self.assertEqual(json.loads(out.getvalue()), {'ready': False, 'reason': 'unsafe_checkout_template'})
        self.assertNotIn(LEAD['email'], out.getvalue())

    def test_cli_non_email_template_preserves_legacy_argument(self):
        with patch.dict(os.environ, {**FLAGS, 'CHECKOUT_URL_TEMPLATE': BASE + '?lead={lead_id}'}, clear=True):
            with patch('sys.argv', ['checkout_link.py', LEAD['id'], '--email', LEAD['email']]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    checkout_link.main()
        self.assertTrue(json.loads(out.getvalue())['ready'])
        self.assertEqual(json.loads(out.getvalue())['checkout_url'], BASE + '?lead=opaque%2Fid')
        self.assertNotIn(LEAD['email'], out.getvalue())


if __name__ == '__main__':
    unittest.main()
