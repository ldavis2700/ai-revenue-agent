import sqlite3
import unittest
from datetime import date
from scripts.settlement_intake import run

class SettlementIntakeTests(unittest.TestCase):
    def test_dedup_and_claimant_separation(self):
        r = dict(case_id="TEST-1", claimant="personal", deadline="2030-01-01",
                 notice_url="https://example.org/notice", claim_url="https://example.org/claim")
        with sqlite3.connect(":memory:") as db:
            counts = run(db, [r, r, dict(r, claimant="business")], date(2026,12,13))
            self.assertEqual(counts, {"eligibility_review":2})
    def test_expired_and_insecure(self):
        r = dict(case_id="TEST-2", claimant="personal", deadline="2020-01-01",
                 notice_url="https://example.org/notice", claim_url="https://example.org/claim")
        with sqlite3.connect(":memory:") as db:
            self.assertEqual(run(db,[r],date(2026,12,13)),{"expired":1})
            self.assertEqual(run(db,[dict(r,deadline="2030-01-01",claim_url="http://example.org")],date(2026,12,13)),{"source_review":1})
