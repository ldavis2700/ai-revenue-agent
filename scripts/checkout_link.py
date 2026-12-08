#!/usr/bin/env python3
"""Generate a checkout URL without hard-coding processor credentials.

Set CHECKOUT_URL_TEMPLATE in the runtime environment, for example a hosted payment
link template containing {lead_id}, {amount}, and {offer} placeholders.
Email interpolation is prohibited.
"""
import argparse
import json
import os
try:
    from .checkout_privacy import render_checkout_template
except ImportError:
    from checkout_privacy import render_checkout_template

DEFAULT_AMOUNT = os.getenv('OFFER_PRICE', '100')
DEFAULT_OFFER = os.getenv('OFFER_NAME', 'AI Customer Response System')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('lead_id')
    parser.add_argument('--email', default='')
    parser.add_argument('--amount', default=DEFAULT_AMOUNT)
    parser.add_argument('--offer', default=DEFAULT_OFFER)
    args = parser.parse_args()

    template = os.getenv('CHECKOUT_URL_TEMPLATE', '').strip()
    if not template:
        print(json.dumps({'ready': False, 'reason': 'CHECKOUT_URL_TEMPLATE_not_configured'}))
        return

    # A payment link is never ready while operational delivery or execution is disabled.
    # This does not replace purchase-intent, funding, and fulfillment verification.
    if (os.getenv('DELIVERY_ENABLED', 'false').strip().lower() != 'true'
            or os.getenv('REVENUE_AGENT_EXECUTION_ENABLED', 'false').strip().lower() != 'true'
            or os.getenv('REVENUE_AGENT_KILL_SWITCH', 'false').strip().lower() != 'false'):
        print(json.dumps({'ready': False, 'reason': 'checkout_not_authorized_for_delivery'}))
        return

    url = render_checkout_template(template, args.lead_id, args.amount, args.offer)
    if url is None:
        print(json.dumps({'ready': False, 'reason': 'unsafe_checkout_template'}))
        return

    print(json.dumps({
        'ready': True,
        'checkout_url': url,
        'lead_id': args.lead_id,
        'amount': float(args.amount),
        'offer': args.offer,
    }))


if __name__ == '__main__':
    main()
