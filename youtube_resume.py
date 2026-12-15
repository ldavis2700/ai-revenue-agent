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
