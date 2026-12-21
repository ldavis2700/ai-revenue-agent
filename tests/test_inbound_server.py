import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from scripts import inbound_server


class InboundServerTests(unittest.TestCase):
    def setUp(self):
        inbound_server.ALLOWED_ORIGINS.clear()
        inbound_server.ALLOWED_ORIGINS.add('https://offer.example')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), inbound_server.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, origin, payload):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        conn.request('POST', '/leads', json.dumps(payload), {
            'Origin': origin, 'Content-Type': 'application/json'})
        response = conn.getresponse()
        body = json.loads(response.read())
        conn.close()
        return response.status, body

    def test_rejects_unknown_origin(self):
        status, body = self.post('https://bad.example', {'email': 'owner@example.com'})
        self.assertEqual(status, 403)
        self.assertEqual(body['errors'], ['origin_not_allowed'])

    def test_accepts_consented_lead(self):
        payload = {'email': 'owner@example.com', 'company': 'Example Co',
                   'contact_consent': True, 'privacy_acknowledged': True,
                   'pain_point': 'Synthetic inquiry needs a reply.',
                   'consent_version': 'contact-v1', 'campaign': 'synthetic-test-only'}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(inbound_server, 'record_intake') as record:
                status, body = self.post('https://offer.example', payload)
                self.assertEqual(status, 202)
                self.assertTrue(body['accepted'])
                record.assert_called_once()
                lead = record.call_args.args[0]
                self.assertEqual(lead['metadata']['campaign'], 'synthetic-test-only')
                self.assertEqual(lead['metadata']['consent_version'], 'contact-v1')

    def test_invalid_consent_never_calls_audit_writer(self):
        base = {'email': 'owner@example.test', 'company': 'Example Co',
                'pain_point': 'Synthetic inquiry needs a reply.',
                'contact_consent': True, 'privacy_acknowledged': True}
        with patch.object(inbound_server, 'record_intake') as record:
            for payload in (base, {**base, 'consent_version': 'contact-v0'},
                            {**base, 'consent_version': 'contact-v1', 'contact_consent': False},
                            {**base, 'consent_version': 'contact-v1', 'contact_consent': 'true'},
                            {**base, 'consent_version': 'contact-v1', 'privacy_acknowledged': 1}, None):
                status, body = self.post('https://offer.example', payload)
                self.assertEqual(status, 422)
                self.assertFalse(body['accepted'])
            record.assert_not_called()


if __name__ == '__main__':
    unittest.main()
