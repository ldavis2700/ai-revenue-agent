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


def has_lone_surrogate(value):
    return re.search(r'[\ud800-\udfff]', value) is not None


def normalize(payload):
    if not isinstance(payload, dict):
        payload = {}
    honeypot = payload.get('website_confirm')
    raw_email = string_value(alias_value(payload, 'contact_email', 'email'))
    email = raw_email.lower()
    raw_company = string_value(alias_value(payload, 'company_name', 'company'))
    company = raw_company.encode('utf-16-le', errors='surrogatepass')[:400].decode('utf-16-le', errors='ignore')
    problem = string_value(payload.get('pain_point'))
    errors = []
    if (honeypot is not None and not isinstance(honeypot, str)) or string_value(honeypot):
        errors.append('spam_check_failed')
    if (has_lone_surrogate(raw_email) or utf16_length(raw_email) > 320 or utf16_length(email) > 320
            or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        errors.append('valid_contact_email_required')
    if not company or has_lone_surrogate(raw_company):
        errors.append('company_name_required')
    if has_lone_surrogate(problem) or not 12 <= utf16_length(problem) <= 1000:
        errors.append('problem_description_12_to_1000_characters_required')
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
        'first_name': str(payload.get('first_name') or '').strip(),
        'last_name': str(payload.get('last_name') or '').strip(),
        'company_name': company,
        'contact_email': email,
        'industry': str(payload.get('industry') or '').strip(),
        'pain_point': problem,
        'website': str(payload.get('website') or '').strip(),
        'contact_allowed': True,
        'source': 'owned_inbound_opt_in',
        'metadata': {
            'consent_recorded_at': now_iso(),
            'consent_version': CONTACT_CONSENT_VERSION,
            'campaign': string_value(payload.get('campaign'))[:120],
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
