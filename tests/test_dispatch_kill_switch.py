"""Offline regression for consistent stop controls at routing and dispatch."""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from dispatch_recovery import dispatch_actions


class DispatchKillSwitchTests(unittest.TestCase):
    def test_router_import_and_default_route_fail_closed(self):
        script = """
import os
from autonomous_cycle import route
action = {'lead_id': 'test', 'action': 'send_initial', 'email': 'test@example.test'}
dispatched, review, blocked = route([action], {'test': 'owned_inbound_opt_in'}, cap=1)
expected_paused = os.environ['EXPECT_PAUSED'] == '1'
assert bool(dispatched) == (not expected_paused), (dispatched, blocked)
assert not review
if expected_paused:
    assert blocked[0]['blocked_reason'] == 'autonomy_disabled'
"""
        for value in (None, 'false', ' FALSE ', 'true', ' TRUE ', '', 'typo', '0', '1'):
            with self.subTest(value=value):
                env = {**os.environ, 'CONSENTED_INBOUND_AUTOMATION_ENABLED': 'true',
                       'EXPECT_PAUSED': '0' if value in (None, 'false', ' FALSE ') else '1'}
                if value is None:
                    env.pop('REVENUE_AGENT_KILL_SWITCH', None)
                else:
                    env['REVENUE_AGENT_KILL_SWITCH'] = value
                subprocess.run([sys.executable, '-c', script], env=env, check=True,
                               capture_output=True, text=True, timeout=20)

    def test_dispatch_rechecks_malformed_stop_before_each_action(self):
        actions = [{'lead_id': 'one'}, {'lead_id': 'two'}]
        for value in ('true', ' TRUE ', '', 'typo', '0', '1'):
            with self.subTest(value=value), patch.dict(os.environ, {
                'REVENUE_AGENT_KILL_SWITCH': 'false',
                'CONSENTED_INBOUND_AUTOMATION_ENABLED': 'true',
            }):
                def first_action(action, path, deliver):
                    os.environ['REVENUE_AGENT_KILL_SWITCH'] = value
                    return {'status': 'delivered'}
                with patch('dispatch_recovery.dispatch_one', side_effect=first_action) as mocked:
                    result = dispatch_actions(actions, 'unused', None)
                self.assertEqual(mocked.call_count, 1)
                self.assertEqual(result[1], {'status': 'blocked', 'reason': 'autonomy_disabled',
                                             'lead_id': 'two'})

    def test_dispatch_explicit_false_still_allows_mocked_work(self):
        with patch.dict(os.environ, {'REVENUE_AGENT_KILL_SWITCH': ' FALSE ',
                                     'CONSENTED_INBOUND_AUTOMATION_ENABLED': 'true'}):
            with patch('dispatch_recovery.dispatch_one', return_value={'status': 'delivered'}) as mocked:
                result = dispatch_actions([{'lead_id': 'one'}], 'unused', None)
            mocked.assert_called_once()
            self.assertEqual(result, [{'status': 'delivered'}])


if __name__ == '__main__':
    unittest.main()
