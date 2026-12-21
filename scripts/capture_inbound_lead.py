#!/usr/bin/env python3
"""Validate and normalize an affirmative inbound lead for the revenue pipeline."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone

CONTACT_CONSENT_VERSION = 'contact-v1'

DB_PATH = os.getenv('REVENUE_DB_PATH', '/files/data/revenue_agent.db')


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def string_value(value):
    return value.strip() if isinstance(value, str) else ''


def alias_value(payload, primary, alias):
    value = payload.get(primary)
    return payload.get(alias) if value is None else value


def utf16_length(value):
    return len(value.encode('utf-16-le', errors='surrogatepass')) // 2


def invalid_stored_text(value):
    return isinstance(value, str) and re.search(r'[\x00\x1c-\x1f\u0085\ud800-\udfff\ufeff]', value) is not None


def bounded_text(value, max_units):
    return string_value(value).encode('utf-16-le', errors='surrogatepass')[:max_units * 2].decode('utf-16-le', errors='ignore')


def normalize(payload):
    if not isinstance(payload, dict):
        payload = {}
    honeypot = payload.get('website_confirm')
    email_value = alias_value(payload, 'contact_email', 'email')
    raw_email = string_value(email_value)
    email = raw_email.lower()
    company_value = alias_value(payload, 'company_name', 'company')
    raw_company = string_value(company_value)
    company = raw_company.encode('utf-16-le', errors='surrogatepass')[:400].decode('utf-16-le', errors='ignore')
    problem = string_value(payload.get('pain_point'))
    errors = []
    if (honeypot is not None and not isinstance(honeypot, str)) or invalid_stored_text(honeypot) or string_value(honeypot):
        errors.append('spam_check_failed')
    # Check raw text before language-specific trimming, truncation or identity hashing.
    if (invalid_stored_text(email_value) or utf16_length(raw_email) > 320 or utf16_length(email) > 320
            or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        errors.append('valid_contact_email_required')
    if not company or invalid_stored_text(company_value):
        errors.append('company_name_required')
    if invalid_stored_text(payload.get('pain_point')) or not 12 <= utf16_length(problem) <= 1000:
        errors.append('problem_description_12_to_1000_characters_required')
    if any(invalid_stored_text(payload.get(key))
           for key in ('first_name', 'last_name', 'industry', 'website', 'campaign')):
        errors.append('invalid_optional_text')
    if payload.get('contact_consent') is not True:
        errors.append('affirmative_contact_consent_required')
    if payload.get('privacy_acknowledged') is not True:
        errors.append('privacy_acknowledgement_required')
    if payload.get('consent_version') != CONTACT_CONSENT_VERSION:
        errors.append('unsupported_consent_version')
    if errors:
        return None, errors

    lead_id = str(payload.get('id') or '').strip()
    if not lead_id:
        lead_id = 'in_' + hashlib.sha256(f'{email}|{company}'.encode()).hexdigest()[:16]
    return {
        'id': lead_id,
        'first_name': bounded_text(payload.get('first_name'), 100),
        'last_name': bounded_text(payload.get('last_name'), 100),
        'company_name': company,
        'contact_email': email,
        'industry': bounded_text(payload.get('industry'), 120),
        'pain_point': problem,
        'website': bounded_text(payload.get('website'), 500),
        'contact_allowed': True,
        'source': 'owned_inbound_opt_in',
        'metadata': {
            'consent_recorded_at': now_iso(),
            'consent_version': CONTACT_CONSENT_VERSION,
            'campaign': bounded_text(payload.get('campaign'), 120),
        },
    }, []


def record_intake(lead, path=DB_PATH):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute('''CREATE TABLE IF NOT EXISTS inbound_intake_audit (
        lead_id TEXT PRIMARY KEY, email_hash TEXT, source TEXT, consent_version TEXT,
        consent_recorded_at TEXT, received_at TEXT
    )''')
    email_hash = hashlib.sha256(lead['contact_email'].encode()).hexdigest()
    # Preserve the first consent audit record on duplicate or replayed IDs.
    conn.execute('''INSERT OR IGNORE INTO inbound_intake_audit
        (lead_id,email_hash,source,consent_version,consent_recorded_at,received_at)
        VALUES (?,?,?,?,?,?)''', (
        lead['id'], email_hash, lead['source'], lead['metadata']['consent_version'],
        lead['metadata']['consent_recorded_at'], now_iso()))
    conn.commit()


def main():
    parser = argparse.ArgumentParser(description='Capture a consented inbound business lead.')
    parser.add_argument('--json', help='Lead JSON; otherwise read JSON from stdin.')
    parser.add_argument('--no-persist', action='store_true')
    args = parser.parse_args()
    raw = args.json if args.json is not None else sys.stdin.read()
    try:
        payload = json.loads(raw or '{}')
    except json.JSONDecodeError:
        print(json.dumps({'accepted': False, 'errors': ['invalid_json']}))
        raise SystemExit(2)
    lead, errors = normalize(payload)
    if errors:
        print(json.dumps({'accepted': False, 'errors': errors}))
        raise SystemExit(2)
    if not args.no_persist:
        record_intake(lead)
    print(json.dumps({'accepted': True, 'leads': [lead]}))


if __name__ == '__main__':
    main()
