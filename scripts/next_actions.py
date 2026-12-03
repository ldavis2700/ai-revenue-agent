#!/usr/bin/env python3
"""Produce the next safe revenue actions from persisted lead/event state."""
import json
import os
import sqlite3
from datetime import datetime, timezone, timedelta
try:
    from .setup_fulfillment import delivery_complete
    from .checkout_link import normalize_checkout_amount, render_checkout
except ImportError:
    from setup_fulfillment import delivery_complete
    from checkout_link import normalize_checkout_amount, render_checkout

DB_PATH = os.getenv('REVENUE_DB_PATH', '/files/data/revenue_agent.db')
FOLLOWUP_HOURS = int(os.getenv('FOLLOWUP_HOURS', '72'))
MAX_FOLLOWUPS = int(os.getenv('MAX_FOLLOWUPS', '2'))
OFFER_PRICE = os.getenv('OFFER_PRICE', '100')
OFFER_NAME = os.getenv('OFFER_NAME', 'AI Customer Response System')
MANAGED_MONTHLY_PRICE = os.getenv('MANAGED_MONTHLY_PRICE', '99')
CHECKOUT_URL_TEMPLATE = os.getenv('CHECKOUT_URL_TEMPLATE', '').strip()
MANAGED_CHECKOUT_URL_TEMPLATE = os.getenv('MANAGED_CHECKOUT_URL_TEMPLATE', '').strip()


def parse_ts(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def checkout_url(lead, template=CHECKOUT_URL_TEMPLATE, amount=OFFER_PRICE, offer=OFFER_NAME):
    if not template:
        return None
    # An interest event alone is not an authorization to sell what cannot be delivered.
    if (os.getenv('DELIVERY_ENABLED', 'false').strip().lower() != 'true'
            or os.getenv('REVENUE_AGENT_EXECUTION_ENABLED', 'false').strip().lower() != 'true'
            or os.getenv('REVENUE_AGENT_KILL_SWITCH', 'false').strip().lower() != 'false'):
        return None
    try:
        url, _ = render_checkout(template, lead['id'], lead['email'], amount, offer)
        return url
    except ValueError:
        return None


def invalid_price_review(lead):
    return {'lead_id': lead['id'], 'action': 'review_reply',
            'reason': 'Invalid configured checkout amount; correct and verify price before any offer or checkout.',
            'company': lead['company'], 'external_action_allowed': False}


def reply_state(kinds):
    """Return the safest next reply state from explicit persisted evidence.

    A generic reply or legacy interest signal remains owner-review only.
    Autonomous closing may advance only when an upstream authenticated classifier
    or operator has persisted the explicit affirmative_purchase_intent event.
    This prevents ambiguous interest from being treated as consent to buy.
    """
    if 'affirmative_purchase_intent' in kinds:
        return 'interested'
    if 'reply' in kinds or 'interested' in kinds:
        return 'review_reply'
    return None


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    now = datetime.now(timezone.utc)
    actions = []
    leads = conn.execute('SELECT * FROM leads').fetchall()

    for lead in leads:
        events = conn.execute('SELECT event_type, created_at, metadata FROM events WHERE lead_id=? ORDER BY created_at', (lead['id'],)).fetchall()
        kinds = [e['event_type'] for e in events]
        if 'refund' in kinds:
            continue
        # A sale is a fulfillment obligation, not proof that setup is complete.
        # Keep internal work visible even if marketing consent was withdrawn.
        sales = [event for event in events if event['event_type'] == 'sale']
        pending_delivery = False
        for sale in sales:
            try:
                metadata = json.loads(sale['metadata'] or '{}')
                event_id = metadata.get('processor_event_id') if isinstance(metadata, dict) else None
            except (ValueError, TypeError):
                event_id = None
            if not event_id or not delivery_complete(conn, lead['id'], event_id):
                pending_delivery = True
                break
        if pending_delivery:
            actions.append({
                'lead_id': lead['id'], 'action': 'fulfill_setup',
                'reason': 'Recorded sale requires payment-linked setup delivery evidence before any upsell.',
                'company': lead['company'], 'external_action_allowed': False,
            })
            continue
        if lead['contact_allowed'] != 1 or 'opt_out' in kinds or 'not_interested' in kinds:
            continue
        if 'managed_plan_active' in kinds:
            continue
        if 'managed_plan_interested' in kinds:
            if 'managed_checkout_sent' in kinds:
                continue
            try:
                amount_text = normalize_checkout_amount(MANAGED_MONTHLY_PRICE)
            except ValueError:
                actions.append(invalid_price_review(lead))
                continue
            managed_offer = f'{OFFER_NAME} Managed Plan'
            url = checkout_url(lead, MANAGED_CHECKOUT_URL_TEMPLATE, MANAGED_MONTHLY_PRICE, managed_offer)
            actions.append({
                'lead_id': lead['id'],
                'action': 'send_managed_checkout' if url else 'human_close_managed',
                'reason': 'customer affirmatively expressed interest in optional managed plan',
                'company': lead['company'],
                'email': lead['email'],
                'checkout_url': url,
                'amount': float(amount_text),
                'billing': 'monthly',
                'offer': managed_offer,
            })
            continue
        if 'sale' in kinds:
            try:
                amount_text = normalize_checkout_amount(MANAGED_MONTHLY_PRICE)
            except ValueError:
                actions.append(invalid_price_review(lead))
                continue
            actions.append({
                'lead_id': lead['id'],
                'action': 'offer_optional_managed_plan',
                'reason': 'Setup customer has payment-linked delivery evidence; optional offer remains review-only.',
                'company': lead['company'],
                'email': lead['email'],
                'amount': float(amount_text),
                'billing': 'monthly',
                'body': (
                    f'Your {OFFER_NAME} setup is complete. If you want ongoing response and follow-up optimization, '
                    f'I also offer an optional managed plan at ${amount_text}/month. '
                    'Nothing changes unless you choose to enroll.'
                ),
            })
            continue
        reply = reply_state(kinds)
        if reply == 'interested':
            if 'checkout_sent' in kinds:
                continue
            try:
                amount_text = normalize_checkout_amount(OFFER_PRICE)
            except ValueError:
                actions.append(invalid_price_review(lead))
                continue
            url = checkout_url(lead)
            actions.append({
                'lead_id': lead['id'],
                'action': 'send_checkout' if url else 'human_close',
                'reason': 'prospect has explicit persisted affirmative purchase intent',
                'company': lead['company'],
                'email': lead['email'],
                'checkout_url': url,
                'amount': float(amount_text),
                'offer': OFFER_NAME,
            })
            continue
        if reply == 'review_reply':
            actions.append({'lead_id': lead['id'], 'action': 'review_reply', 'reason': 'prospect replied or expressed interest but purchase intent is not explicit', 'company': lead['company']})
            continue
        sent_events = [e for e in events if e['event_type'] in {'sent', 'followup_sent'}]
        if not sent_events:
            actions.append({'lead_id': lead['id'], 'action': 'send_initial', 'subject': lead['outreach_subject'], 'body': lead['outreach_body'], 'email': lead['email'], 'company': lead['company']})
            continue
        followups = sum(1 for e in events if e['event_type'] == 'followup_sent')
        last_sent = parse_ts(sent_events[-1]['created_at'])
        if followups < MAX_FOLLOWUPS and now - last_sent >= timedelta(hours=FOLLOWUP_HOURS):
            actions.append({
                'lead_id': lead['id'], 'action': 'send_followup', 'email': lead['email'], 'company': lead['company'],
                'subject': f"Following up: {lead['outreach_subject']}",
                'body': "Hi — just following up on my note. If improving inquiry response and follow-up is useful for your business, I can show you the exact $100 setup before you decide. If not, no problem and I won't keep bothering you."
            })

    print(json.dumps({'generated_at': now.isoformat(), 'actions': actions, 'count': len(actions)}))


if __name__ == '__main__':
    main()
