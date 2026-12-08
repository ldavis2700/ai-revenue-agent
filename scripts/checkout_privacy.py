"""Narrow privacy gate for legacy checkout templates; not a payment authorization."""
from string import Formatter
from urllib.parse import quote, urlsplit

_ALLOWED = frozenset({'lead_id', 'amount', 'offer'})

def render_checkout_template(template, lead_id, amount, offer):
    """Reject email/unknown fields and complex formatting without logging inputs."""
    if not isinstance(template, str) or not template:
        return None
    try:
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None and (field not in _ALLOWED or spec or conversion):
                return None
        # Keep the payment authority static; never render buyer data into a host.
        authority = urlsplit(template).netloc
        if not authority or any(c in authority for c in '{}%\\'):
            return None
        values = {k: quote(str(v), safe='') for k,v in {'lead_id':lead_id,'amount':amount,'offer':offer}.items()}
        url = template.format(**values)
        if "\\" in url or any(ord(c) < 33 or ord(c) == 127 for c in url):
            return None
        parts = urlsplit(url)
        if parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.password is not None or parts.fragment:
            return None
        if parts.netloc != authority or parts.netloc.endswith(':'):
            return None
        if parts.port is not None and not 1 <= parts.port <= 65535:
            return None
        return url
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None
