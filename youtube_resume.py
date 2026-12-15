"""Offline YouTube resumable upload response interpretation; no network or credentials."""
import re
from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class UploadDecision:
    action: str
    offset: Optional[int] = None
    video_id: Optional[str] = None


def interpret_status(status: int, total: int, range_header: Optional[str] = None,
                     video_id: Optional[str] = None) -> UploadDecision:
    """Interpret provider status probe, never infer completion from bytes alone.

    Expired sessions require reconciliation against the authorized channel before
    a fresh session; the caller must persist session identity privately.
    """
    if type(total) is not int or total <= 0 or type(status) is not int:
        raise ValueError('invalid status or file length')
    if status == 308:
        if range_header is None:
            return UploadDecision('resume', 0)
        match = re.fullmatch(r'bytes=0-([0-9]{1,20})', range_header)
        if not match:
            return UploadDecision('reconcile')
        offset = int(match.group(1)) + 1
        if offset >= total:
            return UploadDecision('reconcile')
        return UploadDecision('resume', offset)
    if status in (200, 201):
        if isinstance(video_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
            return UploadDecision('verify_channel_and_processing', video_id=video_id)
        return UploadDecision('reconcile')
    if status in (404, 410):
        return UploadDecision('reconcile_expired_session')
    if status in (429, 500, 502, 503, 504):
        return UploadDecision('backoff_then_probe')
    if status in (401, 403):
        return UploadDecision('blocked_authorization_or_quota')
    return UploadDecision('reconcile')

def validate_session_url(url: str) -> str:
    """Allow only the documented Google YouTube upload endpoint.

    Treat the session URI as secret: never include it in errors or logs.
    This is offline validation only. Transport must disable redirects and
    independently verify OAuth channel ownership before attaching credentials.
    """
    from urllib.parse import urlsplit, parse_qsl
    if (not isinstance(url, str) or not 1 <= len(url) <= 8192
            or any(ord(c) <= 32 or ord(c) >= 127 for c in url)
            or '\\' in url or '#' in url):
        raise ValueError('invalid upload session endpoint')
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.netloc != 'www.googleapis.com'
                or parts.path != '/upload/youtube/v3/videos'
                or parts.fragment):
            raise ValueError
        pairs = parse_qsl(parts.query, keep_blank_values=True,
                          strict_parsing=True, max_num_fields=16,
                          encoding='utf-8', errors='strict')
        query = dict(pairs)
        if (len(query) != len(pairs)
                or query.get('uploadType') != 'resumable'
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,2048}',
                                    query.get('upload_id', ''))):
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError('invalid upload session endpoint') from None
    return url
