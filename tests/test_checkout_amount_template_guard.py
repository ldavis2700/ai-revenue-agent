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


if __name__ == '__main__':
    unittest.main()
