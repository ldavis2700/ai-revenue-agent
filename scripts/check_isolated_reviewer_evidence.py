"""Offline consistency check of redacted isolated reviewer acceptance evidence.
Does not authenticate evidence, contact services, or authorize a release.
Usage: python scripts/check_isolated_reviewer_evidence.py evidence.json
"""
import json
import sys
import unittest
from copy import deepcopy

CANDIDATE = '531a629f6d6d1e7d60ef1e8223b53701cb170a09'
PROJECT = 'cucvayuoqowkqxojkaem'
VERSION = 'contact-v1'
NEGATIVE = {'missing_version', 'stale_version', 'declined_contact', 'declined_privacy'}


def canonical_ref(value):
    return isinstance(value, str) and bool(value) and value == value.strip() and value.isprintable()


def check(e):
    errors = []
    def require(condition, label):
        if not condition:
            errors.append(label)
    if not isinstance(e, dict):
        return ['evidence_not_object']
    require(e.get('candidate') == CANDIDATE, 'candidate_mismatch')
    require(e.get('project') == PROJECT, 'isolated_project_mismatch')
    require(e.get('synthetic_only') is True, 'synthetic_scope_required')
    require(e.get('checkout_paused') is True and e.get('production_dispatch_paused') is True,
            'pause_evidence_missing')
    require(type(e.get('external_dispatch_count')) is int and e['external_dispatch_count'] == 0,
            'external_dispatch_not_zero')
    require(type(e.get('paid_event_count')) is int and e['paid_event_count'] == 0,
            'paid_event_not_zero')
    p = e.get('positive')
    if not isinstance(p, dict):
        return errors + ['positive_evidence_missing']
    lead, tag = p.get('lead_id'), p.get('campaign')
    require(isinstance(lead, str) and bool(lead.strip()), 'lead_id_missing')
    require(isinstance(tag, str) and bool(tag.strip()), 'campaign_missing')
    require(p.get('consent_version') == VERSION and p.get('contact_consent') is True
            and p.get('privacy_acknowledged') is True, 'positive_consent_invalid')
    require(p.get('http_status') == 202 and p.get('previously_received') is False,
            'new_intake_not_established')
    require(type(p.get('lead_delta')) is int and p['lead_delta'] == 1, 'positive_lead_delta_invalid')
    r = p.get('reviewer_receipt')
    if not isinstance(r, dict):
        errors.append('reviewer_receipt_missing')
    else:
        require(r.get('lead_id') == lead and r.get('campaign') == tag
                and r.get('consent_version') == VERSION, 'reviewer_attribution_mismatch')
        require(r.get('acknowledged') is True and r.get('test_only') is True,
                'reviewer_acknowledgement_missing')
        require(all(canonical_ref(r.get(k)) for k in
                    ('reviewer_ref', 'receipt_ref')),
                'reviewer_evidence_refs_missing')
        require(canonical_ref(p.get('submitter_ref')) and canonical_ref(r.get('reviewer_ref'))
                and p['submitter_ref'] != r['reviewer_ref'], 'independent_reviewer_not_distinct')
    negatives = e.get('negative')
    if not isinstance(negatives, dict) or set(negatives) != NEGATIVE:
        return errors + ['negative_scenarios_incomplete']
    for name, n in negatives.items():
        require(isinstance(n, dict) and n.get('http_status') == 422
                and all(type(n.get(k)) is int and n[k] == 0 for k in
                        ('lead_delta', 'reviewer_delta', 'external_dispatch_delta')),
                'negative_not_fail_closed:' + name)
    return errors


class SelfTest(unittest.TestCase):
    def setUp(self):
        self.e = dict(candidate=CANDIDATE, project=PROJECT, synthetic_only=True,
                      checkout_paused=True, production_dispatch_paused=True,
                      external_dispatch_count=0, paid_event_count=0,
                      positive=dict(lead_id='fixture-lead', campaign='fixture-campaign',
                                    consent_version=VERSION, contact_consent=True,
                                    privacy_acknowledged=True, http_status=202,
                                    previously_received=False, lead_delta=1,
                                    submitter_ref='fixture-submitter',
                                    reviewer_receipt=dict(lead_id='fixture-lead', campaign='fixture-campaign',
                                                          consent_version=VERSION, acknowledged=True,
                                                          test_only=True, reviewer_ref='fixture-reviewer',
                                                          receipt_ref='fixture-receipt')),
                      negative={k: dict(http_status=422, lead_delta=0, reviewer_delta=0,
                                        external_dispatch_delta=0) for k in NEGATIVE})
    def test_consistent_fixture(self):
        self.assertEqual(check(self.e), [])
    def test_fail_closed_mutations(self):
        mutations = [
            (('candidate',), 'wrong'), (('project',), 'production'),
            (('synthetic_only',), False), (('checkout_paused',), False),
            (('production_dispatch_paused',), False), (('external_dispatch_count',), 1),
            (('paid_event_count',), 1), (('positive', 'consent_version'), None),
            (('positive', 'previously_received'), True), (('positive', 'reviewer_receipt'), None),
            (('positive', 'reviewer_receipt', 'campaign'), 'wrong'),
            (('positive', 'reviewer_receipt', 'reviewer_ref'), 'fixture-submitter'),
            (('positive', 'reviewer_receipt', 'reviewer_ref'), 'fixture-submitter '),
            (('positive', 'submitter_ref'), ' fixture-reviewer'),
            (('positive', 'reviewer_receipt', 'reviewer_ref'), 'fixture-reviewer\u200b'),
            (('positive', 'reviewer_receipt', 'receipt_ref'), 'fixture-receipt\n'),
            (('negative', 'missing_version', 'lead_delta'), 1),
            (('negative', 'stale_version', 'reviewer_delta'), 1),
            (('negative', 'declined_contact', 'external_dispatch_delta'), 1),
            (('negative', 'declined_privacy', 'http_status'), 202),
        ]
        for path, value in mutations:
            with self.subTest(path=path):
                e = deepcopy(self.e)
                d = e
                for key in path[:-1]:
                    d = d[key]
                d[path[-1]] = value
                self.assertTrue(check(e))


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        unittest.main(argv=[sys.argv[0]])
    elif len(sys.argv) == 2:
        try:
            with open(sys.argv[1], encoding='utf-8') as f:
                errors = check(json.load(f))
        except (OSError, ValueError):
            errors = ['evidence_unreadable']
        print(json.dumps({'evidence_consistent': not errors, 'errors': errors,
                          'hosted_acceptance_verified': False, 'release_authorized': False}))
        sys.exit(bool(errors))
    else:
        sys.exit('Provide a redacted evidence JSON file or --self-test')
