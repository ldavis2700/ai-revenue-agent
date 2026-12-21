import os
import sqlite3
import tempfile
import unittest

from scripts import capture_inbound_lead


class InboundLeadTests(unittest.TestCase):
    def test_requires_affirmative_consent_and_privacy(self):
        lead, errors = capture_inbound_lead.normalize({
            'email': 'owner@example.com', 'company': 'Example Co'})
        self.assertIsNone(lead)
        self.assertIn('affirmative_contact_consent_required', errors)
        self.assertIn('privacy_acknowledgement_required', errors)

    def test_accepts_and_normalizes_owned_opt_in(self):
        lead, errors = capture_inbound_lead.normalize({
            'email': 'OWNER@EXAMPLE.COM', 'company': 'Example Co',
            'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True, 'privacy_acknowledged': True, 'consent_version': 'contact-v1'})
        self.assertEqual(errors, [])
        self.assertTrue(lead['contact_allowed'])
        self.assertEqual(lead['contact_email'], 'owner@example.com')
        self.assertEqual(lead['source'], 'owned_inbound_opt_in')

    def test_honeypot_rejects_submission(self):
        lead, errors = capture_inbound_lead.normalize({
            'email': 'owner@example.com', 'company': 'Example Co',
            'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True, 'privacy_acknowledged': True,
            'website_confirm': 'bot-filled'})
        self.assertIsNone(lead)
        self.assertIn('spam_check_failed', errors)

    def test_audit_hashes_email(self):
        lead, _ = capture_inbound_lead.normalize({
            'email': 'owner@example.com', 'company': 'Example Co',
            'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True, 'privacy_acknowledged': True, 'consent_version': 'contact-v1'})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'agent.db')
            capture_inbound_lead.record_intake(lead, path)
            row = sqlite3.connect(path).execute(
                'SELECT email_hash, source FROM inbound_intake_audit').fetchone()
            self.assertNotEqual(row[0], 'owner@example.com')
            self.assertEqual(row[1], 'owned_inbound_opt_in')


    def test_replayed_id_cannot_overwrite_original_consent_audit(self):
        first, errors = capture_inbound_lead.normalize({
            'id': 'replayed-id', 'email': 'original@example.test',
            'company': 'Original Co', 'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True,
            'privacy_acknowledged': True, 'consent_version': 'contact-v1'})
        self.assertEqual(errors, [])
        later = dict(first)
        later['contact_email'] = 'changed@example.test'
        later['source'] = 'untrusted_replay'
        later['metadata'] = {**first['metadata'],
                             'consent_version': 'replaced-v9',
                             'consent_recorded_at': '2099-01-01T00:00:00+00:00'}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'agent.db')
            capture_inbound_lead.record_intake(first, path)
            with sqlite3.connect(path) as db:
                original = db.execute(
                    'SELECT email_hash, source, consent_version, consent_recorded_at, received_at '
                    'FROM inbound_intake_audit WHERE lead_id = ?', ('replayed-id',)).fetchone()
            capture_inbound_lead.record_intake(later, path)
            with sqlite3.connect(path) as db:
                saved = db.execute(
                    'SELECT email_hash, source, consent_version, consent_recorded_at, received_at '
                    'FROM inbound_intake_audit WHERE lead_id = ?', ('replayed-id',)).fetchone()
                count = db.execute('SELECT COUNT(*) FROM inbound_intake_audit').fetchone()[0]
            self.assertEqual(saved, original)
            self.assertEqual(count, 1)

    def test_distinct_ids_still_record_independent_audits(self):
        lead, errors = capture_inbound_lead.normalize({
            'id': 'first-id', 'email': 'first@example.test',
            'company': 'Example Co', 'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True,
            'privacy_acknowledged': True, 'consent_version': 'contact-v1'})
        self.assertEqual(errors, [])
        second = dict(lead)
        second['id'] = 'second-id'
        second['contact_email'] = 'second@example.test'
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'agent.db')
            capture_inbound_lead.record_intake(lead, path)
            capture_inbound_lead.record_intake(second, path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute(
                    'SELECT COUNT(*) FROM inbound_intake_audit').fetchone()[0], 2)

    def test_rejects_malformed_identity_context_and_nonboolean_consent(self):
        base = {'email': 'buyer@example.test', 'company': 'Buyer Co',
                'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True,
                'privacy_acknowledged': True, 'consent_version': 'contact-v1'}
        for field, value, error in (
            ('email', ['buyer@example.test'], 'valid_contact_email_required'),
            ('email', 'a' * 321 + '@example.test', 'valid_contact_email_required'),
            ('email', 'two words@example.test', 'valid_contact_email_required'),
            ('company', ['Buyer Co'], 'company_name_required'),
            ('contact_consent', 'true', 'affirmative_contact_consent_required'),
            ('privacy_acknowledged', 1, 'privacy_acknowledgement_required'),
            ('website_confirm', False, 'spam_check_failed'),
            ('pain_point', '', 'problem_description_12_to_1000_characters_required'),
        ):
            with self.subTest(field=field, value=value):
                lead, errors = capture_inbound_lead.normalize({**base, field: value})
                self.assertIsNone(lead)
                self.assertIn(error, errors)
        for body in (None, [], 'lead'):
            lead, errors = capture_inbound_lead.normalize(body)
            self.assertIsNone(lead)
            self.assertIn('valid_contact_email_required', errors)

    def test_rejects_ambiguous_email_whitespace_before_trim_in_both_aliases(self):
        base = dict(company_name='Synthetic only', pain_point='Need help with inquiry replies',
                    contact_consent=True, privacy_acknowledged=True, consent_version='contact-v1')
        for field in ('contact_email', 'email'):
            for ch in ('\x1c', '\x1d', '\x1e', '\x1f', '\u0085', '\ufeff'):
                for value in (ch + 'buyer@example.test', 'buyer@example.test' + ch, 'buy' + ch + 'er@example.test'):
                    with self.subTest(field=field, value=repr(value)):
                        lead, errors = capture_inbound_lead.normalize({**base, field: value})
                        self.assertIsNone(lead)
                        self.assertEqual(errors, ['valid_contact_email_required'])
            lead, errors = capture_inbound_lead.normalize({**base, field: ' Buyer@Example.TEST '})
            self.assertEqual(errors, [])
            self.assertEqual(lead['contact_email'], 'buyer@example.test')

    def test_server_controlled_consent_version(self):
        base = {'email': 'buyer@example.test', 'company': 'Buyer Co',
                'pain_point': 'Synthetic inquiry needs a reply.', 'contact_consent': True, 'privacy_acknowledged': True}
        lead, errors = capture_inbound_lead.normalize(base)
        self.assertIsNone(lead)
        self.assertEqual(errors, ['unsupported_consent_version'])
        for payload in ({**base, 'consent_version': 'contact-v1'},):
            lead, errors = capture_inbound_lead.normalize(payload)
            self.assertEqual(errors, [])
            self.assertEqual(lead['metadata']['consent_version'], 'contact-v1')
        for version in (None, '', ' contact-v1 ', 'contact-v2', 1, {}, ['contact-v1']):
            lead, errors = capture_inbound_lead.normalize({**base, 'consent_version': version})
            self.assertIsNone(lead)
            self.assertEqual(errors, ['unsupported_consent_version'])

    def test_rejects_malformed_unicode_in_required_fields(self):
        base = {'contact_email': 'synthetic@example.test', 'company_name': 'Synthetic test only',
                'pain_point': 'Need help responding to inquiries', 'contact_consent': True,
                'privacy_acknowledged': True, 'consent_version': 'contact-v1'}
        for field, value, error in (
            ('contact_email', '\ud800@example.test', 'valid_contact_email_required'),
            ('company_name', 'Synthetic\udfff', 'company_name_required'),
            ('pain_point', 'Need help with\ud800 inquiries', 'problem_description_12_to_1000_characters_required'),
        ):
            with self.subTest(field=field):
                lead, errors = capture_inbound_lead.normalize({**base, field: value})
                self.assertIsNone(lead)
                self.assertEqual(errors, [error])
        lead, errors = capture_inbound_lead.normalize({**base, 'company_name': 'Synthetic \U0001f680',
                                                        'pain_point': 'Need help with \U0001f680 inquiries'})
        self.assertIsNotNone(lead)
        self.assertEqual(errors, [])

    def test_company_cap_preserves_whole_characters(self):
        base = {'contact_email': 'synthetic@example.test', 'pain_point': 'Need help responding to inquiries',
                'contact_consent': True, 'privacy_acknowledged': True, 'consent_version': 'contact-v1'}
        for company, expected in (
            ('x' * 199 + '\U0001f680tail', 'x' * 199),
            ('x' * 198 + '\U0001f680tail', 'x' * 198 + '\U0001f680'),
        ):
            lead, errors = capture_inbound_lead.normalize({**base, 'company_name': company})
            self.assertEqual(errors, [])
            self.assertEqual(lead['company_name'], expected)
        lead, errors = capture_inbound_lead.normalize({**base, 'company_name': 'x' * 201 + '\ud800'})
        self.assertIsNone(lead)
        self.assertEqual(errors, ['company_name_required'])

    def test_rejects_nul_and_malformed_optional_text_and_preserves_unicode(self):
        base = dict(contact_email='synthetic@example.test', company_name='Synthetic only',
                    pain_point='Need help with inquiry replies', contact_consent=True,
                    privacy_acknowledged=True, consent_version='contact-v1')
        for field, error in [('contact_email', 'valid_contact_email_required'),
                             ('company_name', 'company_name_required'),
                             ('pain_point', 'problem_description_12_to_1000_characters_required')]:
            for bad in ['\0', '\ud800']:
                self.assertEqual(capture_inbound_lead.normalize({**base, field: base[field] + bad}), (None, [error]))
        for field, cap in [('first_name', 100), ('last_name', 100), ('industry', 120), ('website', 500), ('campaign', 120)]:
            for bad in ['\0', '\ud800']:
                self.assertEqual(capture_inbound_lead.normalize({**base, field: 'x' * (cap + 1) + bad}),
                                 (None, ['invalid_optional_text']))
            for n in [cap - 1, cap - 2]:
                value = 'x' * n + '\U0001f680'
                lead, errors = capture_inbound_lead.normalize({**base, field: value})
                self.assertEqual(errors, [])
                self.assertEqual(lead['metadata']['campaign'] if field == 'campaign' else lead[field],
                                 'x' * n if n == cap - 1 else value)
        self.assertEqual(capture_inbound_lead.normalize({**base, 'website_confirm': '\ud800'}),
                         (None, ['spam_check_failed']))
        self.assertEqual(capture_inbound_lead.normalize(base)[1], [])


    def test_rejects_ambiguous_whitespace_in_all_raw_text_fields(self):
        base = dict(email='synthetic@example.test', company='Synthetic only',
                    pain_point='Need help with inquiry replies', contact_consent=True,
                    privacy_acknowledged=True, consent_version='contact-v1')
        fields = [('company_name', 'company_name_required'), ('company', 'company_name_required'),
                  ('pain_point', 'problem_description_12_to_1000_characters_required'),
                  ('website_confirm', 'spam_check_failed')]
        fields += [(key, 'invalid_optional_text') for key in
                   ('first_name', 'last_name', 'industry', 'website', 'campaign')]
        for field, error in fields:
            for ch in ('\x1c', '\x1d', '\x1e', '\x1f', '\u0085', '\ufeff'):
                for value in (ch, ch + 'x' * 11, 'x' * 501 + ch):
                    with self.subTest(field=field, value=repr(value)):
                        self.assertEqual(capture_inbound_lead.normalize({**base, field: value}),
                                         (None, [error]))
        lead, errors = capture_inbound_lead.normalize({
            **base, 'company_name': '  Café \U0001f680  ',
            'pain_point': '  Need help with café inquiries  ',
            'website_confirm': '\u00a0\t ', 'first_name': '  Zoë  '})
        self.assertEqual(errors, [])
        self.assertEqual(lead['company_name'], 'Café \U0001f680')
        self.assertEqual(lead['first_name'], 'Zoë')


if __name__ == '__main__':
    unittest.main()
