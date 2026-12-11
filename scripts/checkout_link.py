#!/usr/bin/env python3
"""Generate a checkout URL without hard-coding processor credentials.

Set CHECKOUT_URL_TEMPLATE in the runtime environment, for example a hosted payment
link template containing {lead_id}, {email}, {amount}, and {offer} placeholders.
"""
import argparse
import json
from decimal import Decimal, InvalidOperation
import os
import string
import urllib.parse

DEFAULT_AMOUNT = os.getenv('OFFER_PRICE', '100')
DEFAULT_OFFER = os.getenv('OFFER_NAME', 'AI Customer Response System')


def normalize_checkout_amount(amount):
    """Return a positive, finite, exact-cent USD amount as canonical text."""
    try:
        amount = Decimal(str(amount))
        if (not amount.is_finite() or amount <= 0 or amount > Decimal('99999999.99')
                or amount != amount.quantize(Decimal('0.01'))):
            raise ValueError('invalid amount')
        amount_text = format(amount, '.2f')
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('invalid_checkout_amount') from None
    return amount_text


def render_checkout(template, lead_id, email, amount, offer):
    """Validate syntax only; provider identity and actual price are separate gates."""
    amount_text = normalize_checkout_amount(amount)
    values = {
        'lead_id': urllib.parse.quote(str(lead_id), safe=''),
        'email': urllib.parse.quote(str(email or ''), safe=''),
        'amount': urllib.parse.quote(amount_text, safe=''),
        'offer': urllib.parse.quote(str(offer), safe=''),
    }
    # Restrict formatting to simple placeholders and a literal HTTPS authority.
    # Syntax validation is not proof of provider ownership or actual charge price.
    try:
        raw = urllib.parse.urlsplit(template)
        if (raw.scheme != 'https' or not raw.hostname or raw.username is not None
                or raw.password is not None or '{' in raw.netloc or '}' in raw.netloc
                or '\\' in template or any(ord(c) < 33 or ord(c) == 127 for c in template)):
            raise ValueError('unsafe checkout template')
        _ = raw.port
        for _, field, spec, conversion in string.Formatter().parse(template):
            if field is not None and (field not in values or spec or conversion):
                raise ValueError('unsupported placeholder')
        url = template.format(**values)
        rendered = urllib.parse.urlsplit(url)
        if (rendered.scheme != 'https' or rendered.netloc != raw.netloc
                or rendered.username is not None or rendered.password is not None):
            raise ValueError('unsafe checkout destination')
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ValueError('invalid_checkout_template') from None
    return url, amount_text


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

    try:
        url, amount_text = render_checkout(template, args.lead_id, args.email, args.amount, args.offer)
    except ValueError as exc:
        print(json.dumps({'ready': False, 'reason': str(exc)}))
        return

    print(json.dumps({
        'ready': True,
        'checkout_url': url,
        'lead_id': args.lead_id,
        'amount': float(amount_text),
        'offer': args.offer,
    }))


if __name__ == '__main__':
    main()
