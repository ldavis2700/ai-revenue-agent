"""YouTube upload reconciliation and bounded authenticated read-only checks."""
import re
from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class UploadDecision:
    action: str
    offset: Optional[int] = None
    video_id: Optional[str] = None
    retry_after_seconds: Optional[int] = None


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


def bind_upload_session(conn, *, expected_channel: str, observed_channel: str,
                        media_sha256: str, metadata_sha256: str, total: int,
                        session_url: str) -> None:
    """Record an immutable, hash-only binding in an existing private SQLite DB.

    The caller must obtain observed_channel from an authenticated provider
    response and compute both hashes from actual reviewed bytes. This helper
    neither authenticates the channel nor stores the secret session URL.
    Commit this transaction before network IO. Never auto-replace a binding,
    even for an expired session: reconcile with the provider first.
    """
    import hashlib
    import sqlite3
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)
            or observed_channel != expected_channel
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)
            or type(total) is not int or not 0 < total <= 2**63 - 1):
        raise ValueError('invalid upload binding')
    digest = hashlib.sha256(validate_session_url(session_url).encode('ascii')).hexdigest()
    conn.execute("""CREATE TABLE IF NOT EXISTS youtube_upload_bindings (
        channel TEXT NOT NULL, media_sha256 TEXT NOT NULL,
        metadata_sha256 TEXT NOT NULL, total INTEGER NOT NULL,
        session_sha256 TEXT NOT NULL UNIQUE,
        PRIMARY KEY (channel, media_sha256)
    )""")
    try:
        conn.execute("""INSERT INTO youtube_upload_bindings VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(channel, media_sha256) DO NOTHING""",
            (expected_channel, media_sha256, metadata_sha256, total, digest))
    except sqlite3.IntegrityError:
        raise ValueError('upload binding conflict') from None
    row = conn.execute("""SELECT metadata_sha256, total, session_sha256
        FROM youtube_upload_bindings WHERE channel=? AND media_sha256=?""",
        (expected_channel, media_sha256)).fetchone()
    if row is None or tuple(row) != (metadata_sha256, total, digest):
        raise ValueError('upload binding conflict')


def record_upload_receipt(conn, *, channel: str, media_sha256: str,
                          metadata_sha256: str, session_url: str,
                          video_id: str, observed_channel: str) -> None:
    """Persist a provider upload ID against an existing immutable binding.

    Caller supplies independently authenticated video resource and channel.
    A receipt is not publication, processing success, or monetization.
    Commit before further external action; never overwrite a conflicting ID.
    """
    import hashlib
    import sqlite3
    if (not isinstance(channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel)
            or observed_channel != channel
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)
            or not isinstance(video_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id)):
        raise ValueError('invalid upload receipt')
    digest = hashlib.sha256(validate_session_url(session_url).encode('ascii')).hexdigest()
    try:
        row = conn.execute("""SELECT metadata_sha256, session_sha256
            FROM youtube_upload_bindings WHERE channel=? AND media_sha256=?""",
            (channel, media_sha256)).fetchone()
    except sqlite3.OperationalError:
        raise ValueError('upload receipt binding unavailable') from None
    if row is None or tuple(row) != (metadata_sha256, digest):
        raise ValueError('upload receipt binding mismatch')
    conn.execute("""CREATE TABLE IF NOT EXISTS youtube_upload_receipts (
        channel TEXT NOT NULL, media_sha256 TEXT NOT NULL,
        video_id TEXT NOT NULL UNIQUE,
        PRIMARY KEY (channel, media_sha256)
    )""")
    try:
        conn.execute("""INSERT INTO youtube_upload_receipts VALUES (?, ?, ?)
            ON CONFLICT(channel, media_sha256) DO NOTHING""",
            (channel, media_sha256, video_id))
    except sqlite3.IntegrityError:
        raise ValueError('upload receipt conflict') from None
    saved = conn.execute("""SELECT video_id FROM youtube_upload_receipts
        WHERE channel=? AND media_sha256=?""",
        (channel, media_sha256)).fetchone()
    if saved is None or tuple(saved) != (video_id,):
        raise ValueError('upload receipt conflict')


def verify_video_resource(*, expected_id: str, expected_channel: str,
                          response: dict) -> str:
    """Classify an authenticated videos.list result, without network effects.

    The caller must use owner-authorized OAuth and request snippet,status,
    processingDetails for the exact previously recorded video ID. This does
    not verify the response's provenance or public watch-page availability.
    Never treat a missing/mismatched result as permission to upload again.
    """
    if (not isinstance(expected_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{11}', expected_id)
            or not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)):
        raise ValueError('invalid video verification identity')
    if (not isinstance(response, dict) or 'error' in response
            or response.get('nextPageToken') or response.get('prevPageToken')):
        return 'reconcile'
    page = response.get('pageInfo')
    if page is not None and (not isinstance(page, dict)
            or type(page.get('totalResults')) is not int
            or page['totalResults'] != 1):
        return 'reconcile'
    items = response.get('items')
    if not isinstance(items, list) or len(items) != 1:
        return 'reconcile'
    video = items[0]
    if not isinstance(video, dict) or video.get('id') != expected_id:
        return 'reconcile'
    snippet = video.get('snippet')
    status = video.get('status')
    processing = video.get('processingDetails')
    if (not isinstance(snippet, dict) or not isinstance(status, dict)
            or snippet.get('channelId') != expected_channel):
        return 'reconcile'
    upload = status.get('uploadStatus')
    privacy = status.get('privacyStatus')
    if upload in ('failed', 'rejected', 'deleted'):
        return 'blocked_provider_failure'
    if not isinstance(processing, dict):
        return 'reconcile'
    phase = processing.get('processingStatus')
    if phase in ('failed', 'terminated'):
        return 'blocked_provider_failure'
    if upload not in ('uploaded', 'processed') or privacy not in ('private', 'unlisted', 'public'):
        return 'reconcile'
    if phase == 'processing':
        return 'wait_processing'
    if phase != 'succeeded' or upload != 'processed':
        return 'reconcile'
    return 'provider_reports_public' if privacy == 'public' else 'processed_nonpublic'


def verify_owned_channel(*, expected_channel: str, response: dict) -> str:
    """Validate a channels.list(mine=true, part=id) response before uploads.

    The caller must authenticate the actual upload credential, use the same
    credential for this request, disable redirects, and verify quota separately.
    This helper is not proof of OAuth provenance or upload permission.
    Ambiguous, paginated, or mismatched results fail closed.
    """
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)):
        raise ValueError('invalid expected channel')
    if (not isinstance(response, dict) or 'error' in response
            or response.get('nextPageToken') or response.get('prevPageToken')):
        return 'blocked_channel_verification'
    items = response.get('items')
    if not isinstance(items, list) or len(items) != 1:
        return 'blocked_channel_verification'
    item = items[0]
    if (not isinstance(item, dict) or item.get('id') != expected_channel):
        return 'blocked_channel_verification'
    page = response.get('pageInfo')
    if page is not None and (not isinstance(page, dict)
            or type(page.get('totalResults')) is not int
            or page['totalResults'] != 1):
        return 'blocked_channel_verification'
    return 'matched_expected_channel'


def _read_youtube_resource(*, access_token: str, path: str):
    """Bounded fixed-host read for internal, validated resource paths."""
    import http.client
    import json
    if (not isinstance(access_token, str)
            or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,4096}={0,2}', access_token)):
        return None

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('ambiguous JSON')
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError('invalid JSON constant')

    connection = None
    try:
        connection = http.client.HTTPSConnection('www.googleapis.com', timeout=10)
        connection.request('GET', path,
                           headers={'Authorization': 'Bearer ' + access_token,
                                    'Accept': 'application/json',
                                    'Accept-Encoding': 'identity'})
        response = connection.getresponse()
        if response.status != 200:
            return None
        body = response.read(65537)
        if len(body) > 65536:
            return None
        return json.loads(body.decode('utf-8'), object_pairs_hook=unique_keys,
                          parse_constant=reject_constant)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return None
    finally:
        if connection is not None:
            try:
                connection.close()
            except (OSError, http.client.HTTPException):
                pass


def check_authenticated_channel(*, access_token: str, expected_channel: str) -> str:
    """Check channel ownership with the caller's exact credential; no upload."""
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)):
        raise ValueError('invalid expected channel')
    payload = _read_youtube_resource(
        access_token=access_token, path='/youtube/v3/channels?part=id&mine=true')
    return verify_owned_channel(expected_channel=expected_channel, response=payload)


def check_authenticated_video(*, access_token: str, expected_id: str,
                              expected_channel: str) -> str:
    """Read the exact video's owner-only processing, channel and privacy status.

    This is read-only reconciliation evidence, not an upload, publication
    receipt, proof of public playback, or permission to retry a failed send.
    The caller must verify credential provenance and channel ownership.
    """
    if (not isinstance(expected_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{11}', expected_id)
            or not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)):
        raise ValueError('invalid video verification identity')
    payload = _read_youtube_resource(
        access_token=access_token,
        path='/youtube/v3/videos?part=snippet%2Cstatus%2CprocessingDetails&id=' + expected_id)
    return verify_video_resource(expected_id=expected_id,
                                 expected_channel=expected_channel, response=payload)


def reconcile_recorded_upload(conn, *, access_token: str, expected_channel: str,
                              media_sha256: str, metadata_sha256: str,
                              _reserved_day: str | None = None,
                              reviewed_metadata: dict | None = None) -> str:
    """Read a previously recorded upload using the same owner credential.

    Never creates or changes a binding, starts an upload, or marks publication.
    A missing or inconsistent receipt stays in reconciliation. The caller must
    supply the hashes of the reviewed bytes, secure authorized credentials and
    independently verified API quota. Provider public status is not a playback
    or monetization receipt.
    """
    import sqlite3
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)):
        raise ValueError('invalid upload reconciliation identity')
    if reviewed_metadata is not None:
        try:
            _, _, digest = prepare_upload_metadata(**reviewed_metadata)
        except (TypeError, ValueError):
            return 'metadata_mismatch_or_unverified'
        if digest != metadata_sha256:
            return 'metadata_mismatch_or_unverified'
    def committed_receipt():
        if conn.in_transaction:
            return None
        try:
            rows = conn.execute("""SELECT b.metadata_sha256, r.video_id
                FROM youtube_upload_bindings AS b
                JOIN youtube_upload_receipts AS r
                  ON b.channel=r.channel AND b.media_sha256=r.media_sha256
                WHERE b.channel=? AND b.media_sha256=? LIMIT 2""",
                (expected_channel, media_sha256)).fetchall()
        except sqlite3.Error:
            return None
        if (len(rows) != 1 or rows[0][0] != metadata_sha256
                or not isinstance(rows[0][1], str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{11}', rows[0][1])):
            return None
        return rows[0][1]

    video_id = committed_receipt()
    if video_id is None or (_reserved_day is not None and _pacific_quota_day() != _reserved_day):
        return 'reconcile'
    if check_authenticated_channel(access_token=access_token,
                                   expected_channel=expected_channel) != 'matched_expected_channel':
        return 'blocked_channel_verification'
    # Ownership verification takes place outside the database. Refuse to use
    # a receipt that was changed or became uncommitted during that request.
    if (committed_receipt() != video_id
            or (_reserved_day is not None and _pacific_quota_day() != _reserved_day)):
        return 'reconcile'
    if reviewed_metadata is None:
        result = check_authenticated_video(access_token=access_token,
                                           expected_id=video_id,
                                           expected_channel=expected_channel)
    else:
        response = _read_youtube_resource(access_token=access_token,
            path='/youtube/v3/videos?part=snippet%2Cstatus%2CprocessingDetails%2CpaidProductPlacementDetails&id=' + video_id)
        result = verify_reviewed_video_metadata(expected_id=video_id,
            expected_channel=expected_channel, reviewed_metadata_sha256=metadata_sha256,
            response=response, **reviewed_metadata)
    # Neither a changed receipt nor a quota-day rollover can certify acceptance.
    return result if (committed_receipt() == video_id and
        (_reserved_day is None or _pacific_quota_day() == _reserved_day)) else 'reconcile'


def reconcile_reserved_recorded_upload(conn, *, project_id: str, attempt_id: str,
                                       general_limit: int, upload_limit: int,
                                       access_token: str, expected_channel: str,
                                       media_sha256: str, metadata_sha256: str,
                                       reviewed_metadata: dict | None = None) -> str:
    """Conservatively reserve two general units for channel and video reads.

    The operator independently verifies the OAuth quota project and available
    allowance. Use the shared durable DB. No upload, receipt mutation, or
    publication occurs. Duplicate attempts and rollover fail closed.
    """
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)
            or not isinstance(access_token, str) or not access_token.strip()):
        raise ValueError('invalid reserved receipt reconciliation identity')
    if reviewed_metadata is not None:
        if not isinstance(reviewed_metadata, dict):
            return 'metadata_mismatch_or_unverified'
        reviewed_metadata = dict(reviewed_metadata)
        try:
            _, _, digest = prepare_upload_metadata(**reviewed_metadata)
        except (TypeError, ValueError):
            return 'metadata_mismatch_or_unverified'
        if digest != metadata_sha256:
            return 'metadata_mismatch_or_unverified'
    day = _pacific_quota_day()
    if not reserve_reconciliation_quota(conn, project_id=project_id,
            attempt_id=attempt_id, general_units=2, upload_units=0,
            general_limit=general_limit, upload_limit=upload_limit):
        return 'reconcile'
    if _pacific_quota_day() != day:
        return 'reconcile'
    return reconcile_recorded_upload(conn, access_token=access_token,
            expected_channel=expected_channel, media_sha256=media_sha256,
            metadata_sha256=metadata_sha256, _reserved_day=day,
            **({'reviewed_metadata': reviewed_metadata} if reviewed_metadata is not None else {}))


def prepare_status_probe(conn, *, expected_channel: str, media_sha256: str,
                         metadata_sha256: str, total: int, session_url: str):
    """Return a zero-byte status-probe request only for a committed binding.

    The result contains a secret path; do not log or persist it. This helper
    does not send a request or authorize a retry. The transport must verify
    the same owner OAuth credential, quota, and TLS host before using it.
    If a receipt already exists, reconcile that exact video instead.
    """
    import hashlib
    import sqlite3
    from urllib.parse import urlsplit
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)
            or type(total) is not int or not 0 < total <= 2**63 - 1):
        raise ValueError('invalid status probe binding')
    url = validate_session_url(session_url)
    digest = hashlib.sha256(url.encode('ascii')).hexdigest()
    if conn.in_transaction:
        return None
    try:
        bindings = conn.execute("""SELECT metadata_sha256,total,session_sha256
            FROM youtube_upload_bindings WHERE channel=? AND media_sha256=?
            LIMIT 2""", (expected_channel, media_sha256)).fetchall()
        if len(bindings) != 1 or tuple(bindings[0]) != (metadata_sha256, total, digest):
            return None
        # An absent receipts table is expected before the first receipt.
        tables = conn.execute("""SELECT name FROM sqlite_master
            WHERE type='table' AND name='youtube_upload_receipts'""").fetchall()
        if tables and conn.execute("""SELECT 1 FROM youtube_upload_receipts
            WHERE channel=? AND media_sha256=? LIMIT 1""",
            (expected_channel, media_sha256)).fetchone():
            return None
    except sqlite3.Error:
        return None
    parts = urlsplit(url)
    return ('PUT', parts.path + '?' + parts.query,
            {'Content-Length': '0', 'Content-Range': 'bytes */' + str(total)}, b'')


def execute_status_probe(conn, *, access_token: str, expected_channel: str,
                         media_sha256: str, metadata_sha256: str, total: int,
                         session_url: str, _reserved_day: str | None = None) -> UploadDecision:
    """Probe an existing committed session without sending video bytes.

    Caller must have authorized OAuth, securely retrieved the secret session
    URI, and independently reserved quota for both requests. Caller owns
    exclusive session execution and retry/backoff policy. This does not start
    sessions, upload media, record receipts, or publish videos.
    """
    args = dict(expected_channel=expected_channel, media_sha256=media_sha256,
                metadata_sha256=metadata_sha256, total=total, session_url=session_url)
    if prepare_status_probe(conn, **args) is None:
        return UploadDecision('reconcile')
    if _reserved_day is not None and _pacific_quota_day() != _reserved_day:
        return UploadDecision('reconcile')
    if check_authenticated_channel(access_token=access_token,
                                   expected_channel=expected_channel) != 'matched_expected_channel':
        return UploadDecision('blocked_channel_verification')
    # Recheck after the external ownership read in case a receipt appeared.
    request = prepare_status_probe(conn, **args)
    if request is None:
        return UploadDecision('reconcile')
    if _reserved_day is not None and _pacific_quota_day() != _reserved_day:
        return UploadDecision('reconcile')
    decision = _send_status_probe(access_token, total, request)
    # A concurrent receipt/binding change invalidates even a successful probe.
    # This is a recheck, not a substitute for exclusive execution by the caller.
    return decision if prepare_status_probe(conn, **args) == request else UploadDecision('reconcile')


def _retry_after_seconds(values, *, now=None):
    """Parse one Retry-After delta or HTTP-date; reject ambiguous guidance."""
    from datetime import datetime, timezone
    from email.utils import parsedate_to_datetime
    import math
    if len(values) != 1 or not isinstance(values[0], str):
        raise ValueError('ambiguous retry guidance')
    value = values[0].strip()
    if re.fullmatch(r'[0-9]{1,10}', value):
        return int(value)
    try:
        date = parsedate_to_datetime(value)
        if date is None or date.tzinfo is None:
            raise ValueError('invalid retry guidance')
        current = now if now is not None else datetime.now(timezone.utc)
        return max(0, math.ceil((date - current).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        raise ValueError('invalid retry guidance') from None


def _send_status_probe(access_token, total, request):
    """Internal transport; caller validates binding before and after IO."""
    import http.client
    import json
    method, path, headers, body = request

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('ambiguous JSON')
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError('invalid JSON constant')

    connection = None
    try:
        connection = http.client.HTTPSConnection('www.googleapis.com', timeout=10)
        connection.request(method, path, body=body,
                           headers=dict(headers, Authorization='Bearer ' + access_token,
                                        Accept='application/json', **{'Accept-Encoding': 'identity'}))
        response = connection.getresponse()
        status = response.status
        if status == 308:
            ranges = [v for k, v in response.getheaders() if k.lower() == 'range']
            if len(ranges) > 1:
                return UploadDecision('reconcile')
            # A redirect or replacement session is never followed automatically.
            if any(k.lower() == 'location' for k, _ in response.getheaders()):
                return UploadDecision('reconcile')
            decision = interpret_status(status, total, ranges[0] if ranges else None)
            retry = [v for k, v in response.getheaders() if k.lower() == 'retry-after']
            if retry and decision.action == 'resume':
                # Re-probe after the requested delay; never replay a PUT.
                return UploadDecision('backoff_then_probe',
                                      retry_after_seconds=_retry_after_seconds(retry))
            return decision
        if status in (200, 201):
            # A completion receipt must not also announce a replacement
            # session or a partial byte range. Reconcile contradictory replies
            # rather than recording an ambiguous video ID.
            if any(k.lower() in ('location', 'range') for k, _ in response.getheaders()):
                return UploadDecision('reconcile')
            raw = response.read(65537)
            if len(raw) > 65536:
                return UploadDecision('reconcile')
            payload = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_keys,
                                 parse_constant=reject_constant)
            if not isinstance(payload, dict) or 'error' in payload:
                return UploadDecision('reconcile')
            return interpret_status(status, total, video_id=payload.get('id'))
        decision = interpret_status(status, total)
        if decision.action == 'backoff_then_probe':
            retry = [v for k, v in response.getheaders() if k.lower() == 'retry-after']
            if retry:
                return UploadDecision('backoff_then_probe',
                                      retry_after_seconds=_retry_after_seconds(retry))
        return decision
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return UploadDecision('reconcile')
    finally:
        if connection is not None:
            try:
                connection.close()
            except (OSError, http.client.HTTPException):
                pass


def _pacific_quota_day():
    """Provider quota resets at midnight Pacific, including DST transitions."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    return datetime.now(timezone.utc).astimezone(ZoneInfo('America/Los_Angeles')).date().isoformat()


def reserve_reconciliation_quota(conn, *, project_id: str, attempt_id: str,
                                 general_units: int, upload_units: int,
                                 general_limit: int, upload_limit: int) -> bool:
    """Atomically burn local quota for one prospective provider IO attempt.

    Caller must independently establish the actual OAuth quota project, current
    remaining allowance, method-specific charges (including status probes),
    and a dedicated shared durable DB covering every caller of that project.
    Limits are conservative local ceilings, not provider-reported balance.
    No defaults; no refunds after errors/uncertain requests. A duplicate
    attempt never authorizes another request, even across a day boundary.
    Requires exclusive execution separately; does not authorize any network IO.
    """
    import sqlite3
    if (not isinstance(project_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', project_id)
            or not isinstance(attempt_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', attempt_id)
            or any(type(v) is not int or not 0 <= v <= 10**9 for v in
                   (general_units, upload_units, general_limit, upload_limit))
            or general_units + upload_units == 0):
        raise ValueError('invalid quota reservation')
    if conn.in_transaction:
        return False
    day = _pacific_quota_day()
    try:
        # A temporary or in-memory main database cannot preserve quota burns
        # across process restarts; reject it before admitting any attempt.
        if not any(row[1] == 'main' and row[2] for row in
                   conn.execute('PRAGMA database_list')):
            return False
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("""CREATE TABLE IF NOT EXISTS youtube_quota_attempts (
            project_id TEXT NOT NULL, attempt_id TEXT NOT NULL,
            quota_day TEXT NOT NULL, general_units INTEGER NOT NULL,
            upload_units INTEGER NOT NULL, PRIMARY KEY(project_id,attempt_id),
            CHECK(general_units >= 0 AND upload_units >= 0)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS youtube_quota_ceilings (
            project_id TEXT NOT NULL, quota_day TEXT NOT NULL,
            general_limit INTEGER NOT NULL, upload_limit INTEGER NOT NULL,
            PRIMARY KEY(project_id,quota_day)
        )""")
        # A configuration edit cannot raise a previously established day's cap.
        conn.execute("""INSERT INTO youtube_quota_ceilings VALUES (?,?,?,?)
            ON CONFLICT(project_id,quota_day) DO UPDATE SET
              general_limit=min(general_limit,excluded.general_limit),
              upload_limit=min(upload_limit,excluded.upload_limit)""",
            (project_id,day,general_limit,upload_limit))
        limits = conn.execute("""SELECT general_limit,upload_limit
            FROM youtube_quota_ceilings WHERE project_id=? AND quota_day=?""",
            (project_id,day)).fetchone()
        used = conn.execute("""SELECT coalesce(sum(general_units),0),
            coalesce(sum(upload_units),0) FROM youtube_quota_attempts
            WHERE project_id=? AND quota_day=?""", (project_id,day)).fetchone()
        duplicate = conn.execute("""SELECT 1 FROM youtube_quota_attempts
            WHERE project_id=? AND attempt_id=?""", (project_id,attempt_id)).fetchone()
        if (duplicate or used[0]+general_units > limits[0]
                or used[1]+upload_units > limits[1] or _pacific_quota_day() != day):
            conn.commit()
            return False
        conn.execute('INSERT INTO youtube_quota_attempts VALUES (?,?,?,?,?)',
                     (project_id,attempt_id,day,general_units,upload_units))
        conn.commit()
        # If midnight passed during commit, do not allow IO on the old day.
        return _pacific_quota_day() == day
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()
        return False


def _execute_reserved_session_action(conn, *, project_id: str, attempt_id: str,
                                  general_units: int, upload_units: int,
                                  general_limit: int, upload_limit: int,
                                  access_token: str, expected_channel: str,
                                  media_sha256: str, metadata_sha256: str,
                                  total: int, session_url: str,
                                  chunk_spec=None, verify_completion=False) -> UploadDecision:
    """Shared exclusive guard for a probe or one freshly probed chunk; no publishing scheduler.

    All cooperating workers must use the same private durable database and
    this guard for a given binding. Project, credential provenance and costs
    for BOTH provider calls must be verified independently by the operator.
    A crashed process leaves its claim in place for manual reconciliation;
    there is deliberately no time-based takeover or automatic replay.
    Persist provider retry delays per binding before releasing a claim; a
    60-second minimum applies to guarded transient responses. Callers may
    use a longer exponential backoff and must still re-probe after it.
    """
    import sqlite3
    import math
    import time
    # Every probe includes an authenticated channels.list call (one general
    # quota unit). The independently established status-probe cost is additional.
    # Reject under-reservation before claiming a session or making any request.
    if type(general_units) is not int or general_units < 1:
        raise ValueError('channel verification requires general quota')
    args = dict(expected_channel=expected_channel, media_sha256=media_sha256,
                metadata_sha256=metadata_sha256, total=total, session_url=session_url)
    if prepare_status_probe(conn, **args) is None:
        return UploadDecision('reconcile')
    if (not isinstance(attempt_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', attempt_id)):
        raise ValueError('invalid attempt identity')
    if not any(row[1] == 'main' and row[2] for row in
               conn.execute('PRAGMA database_list')):
        return UploadDecision('reconcile')
    key = (expected_channel, media_sha256)
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("""CREATE TABLE IF NOT EXISTS youtube_probe_claims (
            channel TEXT NOT NULL, media_sha256 TEXT NOT NULL,
            attempt_id TEXT NOT NULL, PRIMARY KEY(channel, media_sha256)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS youtube_probe_cooldowns (
            channel TEXT NOT NULL, media_sha256 TEXT NOT NULL,
            not_before INTEGER NOT NULL CHECK(not_before >= 0),
            PRIMARY KEY(channel, media_sha256)
        )""")
        cooldown = conn.execute("""SELECT not_before FROM youtube_probe_cooldowns
            WHERE channel=? AND media_sha256=?""", key).fetchone()
        if cooldown is not None:
            remaining = math.ceil(cooldown[0] - time.time())
            if remaining > 0:
                conn.commit()
                return UploadDecision('backoff_then_probe', retry_after_seconds=remaining)
        inserted = conn.execute("""INSERT INTO youtube_probe_claims VALUES (?,?,?)
            ON CONFLICT(channel,media_sha256) DO NOTHING""",
            (*key, attempt_id)).rowcount
        conn.commit()
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()
        return UploadDecision('reconcile')
    if inserted != 1:
        return UploadDecision('reconcile')
    result = UploadDecision('reconcile')
    released = False
    try:
        day = _pacific_quota_day()
        if (reserve_reconciliation_quota(conn, project_id=project_id,
                attempt_id=attempt_id, general_units=general_units,
                upload_units=upload_units, general_limit=general_limit,
                upload_limit=upload_limit)
                and _pacific_quota_day() == day):
            result = execute_status_probe(conn, access_token=access_token,
                                          _reserved_day=day, **args)
            if chunk_spec is not None and result.action == 'resume':
                result = _send_fresh_reviewed_chunk(
                    conn, access_token=access_token, day=day, decision=result,
                    media_path=chunk_spec[0], chunk_size=chunk_spec[1], **args)
            if verify_completion and result.action == 'verify_channel_and_processing':
                result = _commit_authenticated_completion(conn, access_token=access_token,
                    day=day, attempt_id=attempt_id, decision=result, **args)
    finally:
        # Never clear a different worker's claim; never refund quota.
        try:
            if not conn.in_transaction:
                conn.execute('BEGIN IMMEDIATE')
                # Persist provider delay before releasing the exclusive claim.
                # Failure rolls back both operations, retaining the claim.
                if result.action == 'backoff_then_probe':
                    delay = result.retry_after_seconds
                    delay = max(60, delay if delay is not None else 0)
                    deadline = math.ceil(time.time()) + delay
                    conn.execute("""INSERT INTO youtube_probe_cooldowns
                        SELECT channel, media_sha256, ? FROM youtube_probe_claims
                        WHERE channel=? AND media_sha256=? AND attempt_id=?
                        ON CONFLICT(channel,media_sha256) DO UPDATE SET
                        not_before=max(not_before,excluded.not_before)""",
                        (deadline, *key, attempt_id))
                released = conn.execute("""DELETE FROM youtube_probe_claims
                    WHERE channel=? AND media_sha256=? AND attempt_id=?""",
                    (*key, attempt_id)).rowcount == 1
                conn.commit()
        except sqlite3.Error:
            if conn.in_transaction:
                conn.rollback()
            released = False
    return result if released else UploadDecision('reconcile')



def _commit_authenticated_completion(conn, *, access_token, day, attempt_id, decision,
                                     expected_channel, media_sha256, metadata_sha256,
                                     total, session_url):
    """Verify an observed completion and persist its ID before releasing the claim.

    Invoked only inside the reserved session guard after an authenticated probe.
    A receipt is not publication, playback, monetization, or full metadata QA.
    No new upload or retry is permitted here.
    """
    import hashlib
    import sqlite3
    video_id = decision.video_id
    if (not isinstance(video_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id)
            or _pacific_quota_day() != day):
        return UploadDecision('reconcile')
    args = dict(expected_channel=expected_channel, media_sha256=media_sha256,
                metadata_sha256=metadata_sha256, total=total, session_url=session_url)
    if prepare_status_probe(conn, **args) is None:
        return UploadDecision('reconcile')
    verified = check_authenticated_video(access_token=access_token,
                                          expected_id=video_id,
                                          expected_channel=expected_channel)
    if verified not in ('wait_processing', 'processed_nonpublic', 'provider_reports_public'):
        return UploadDecision('reconcile')
    if _pacific_quota_day() != day or conn.in_transaction:
        return UploadDecision('reconcile')
    try:
        conn.execute('BEGIN IMMEDIATE')
        key = (expected_channel, media_sha256)
        claim = conn.execute("""SELECT attempt_id FROM youtube_probe_claims
            WHERE channel=? AND media_sha256=?""", key).fetchone()
        binding = conn.execute("""SELECT metadata_sha256,total,session_sha256
            FROM youtube_upload_bindings WHERE channel=? AND media_sha256=?""", key).fetchone()
        digest = hashlib.sha256(validate_session_url(session_url).encode('ascii')).hexdigest()
        if (claim is None or tuple(claim) != (attempt_id,)
                or binding is None or tuple(binding) != (metadata_sha256, total, digest)
                or _pacific_quota_day() != day):
            conn.rollback()
            return UploadDecision('reconcile')
        record_upload_receipt(conn, channel=expected_channel,
            observed_channel=expected_channel, media_sha256=media_sha256,
            metadata_sha256=metadata_sha256, session_url=session_url, video_id=video_id)
        conn.commit()
        return UploadDecision('receipt_recorded', video_id=video_id)
    except (sqlite3.Error, ValueError):
        if conn.in_transaction:
            conn.rollback()
        return UploadDecision('reconcile')


def execute_reserved_completion_probe(conn, *, project_id: str, attempt_id: str,
                                      probe_general_units: int, probe_upload_units: int,
                                      general_limit: int, upload_limit: int,
                                      access_token: str, expected_channel: str,
                                      media_sha256: str, metadata_sha256: str, total: int,
                                      session_sha256: str, private_directory) -> UploadDecision:
    """Probe only, independently verify completion, and commit a private receipt.

    Reserves the verified probe costs (including channels.list) plus one
    general unit for videos.list. No media PUT, session start, or publishing.
    Requires actual authorized OAuth/project, quota and private persistence.
    A non-completion or uncertain outcome never creates a receipt.
    """
    if (not isinstance(access_token, str)
            or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,4096}={0,2}', access_token)
            or type(probe_general_units) is not int or not 1 <= probe_general_units < 10**9
            or type(probe_upload_units) is not int or not 0 <= probe_upload_units <= 10**9):
        return UploadDecision('blocked_preflight')
    try:
        session_url = load_private_session(private_directory, session_sha256)
    except (ValueError, OSError, TypeError):
        return UploadDecision('reconcile')
    return _execute_reserved_session_action(
        conn, project_id=project_id, attempt_id=attempt_id,
        general_units=probe_general_units + 1, upload_units=probe_upload_units,
        general_limit=general_limit, upload_limit=upload_limit,
        access_token=access_token, expected_channel=expected_channel,
        media_sha256=media_sha256, metadata_sha256=metadata_sha256,
        total=total, session_url=session_url, verify_completion=True)


def execute_reserved_status_probe(conn, *, project_id: str, attempt_id: str,
                                  general_units: int, upload_units: int,
                                  general_limit: int, upload_limit: int,
                                  access_token: str, expected_channel: str,
                                  media_sha256: str, metadata_sha256: str,
                                  total: int, session_url: str) -> UploadDecision:
    """Status-only public entry point; never sends media."""
    return _execute_reserved_session_action(
        conn, project_id=project_id, attempt_id=attempt_id,
        general_units=general_units, upload_units=upload_units,
        general_limit=general_limit, upload_limit=upload_limit,
        access_token=access_token, expected_channel=expected_channel,
        media_sha256=media_sha256, metadata_sha256=metadata_sha256,
        total=total, session_url=session_url)


def _send_fresh_reviewed_chunk(conn, *, access_token, day, decision, media_path,
                               chunk_size, expected_channel, media_sha256,
                               metadata_sha256, total, session_url):
    """Internal only: invoked while the shared durable probe claim is held.

    Never use an offset supplied by a caller or cached from an earlier run.
    The caller has already reserved quota for both PUTs and the ownership GET.
    """
    args = dict(expected_channel=expected_channel, media_sha256=media_sha256,
                metadata_sha256=metadata_sha256, total=total, session_url=session_url)
    try:
        request = prepare_status_probe(conn, **args)
        if request is None or _pacific_quota_day() != day:
            return UploadDecision('reconcile')
        headers, body = prepare_reviewed_upload_chunk(
            media_path, media_sha256=media_sha256, total=total,
            decision=decision, chunk_size=chunk_size)
        if (prepare_status_probe(conn, **args) != request
                or _pacific_quota_day() != day):
            return UploadDecision('reconcile')
    except (ValueError, OSError):
        return UploadDecision('reconcile')
    # Same fixed TLS endpoint and bounded response parser as the probe.
    # No automatic redirects, retries or cached offsets.
    result = _send_status_probe(access_token, total,
                                ('PUT', request[1], headers, body))
    if prepare_status_probe(conn, **args) != request:
        return UploadDecision('reconcile')
    if result.action == 'resume':
        if not decision.offset <= result.offset <= decision.offset + len(body):
            return UploadDecision('reconcile')
        if result.offset == decision.offset:
            return UploadDecision('backoff_then_probe', retry_after_seconds=60)
        return UploadDecision('probe_required')
    if (result.action == 'verify_channel_and_processing'
            and decision.offset + len(body) != total):
        return UploadDecision('reconcile')
    return result


def execute_reserved_upload_chunk(conn, *, project_id: str, attempt_id: str,
                                  probe_general_units: int, probe_upload_units: int,
                                  chunk_general_units: int, chunk_upload_units: int,
                                  general_limit: int, upload_limit: int,
                                  access_token: str, expected_channel: str,
                                  media_sha256: str, metadata_sha256: str, total: int,
                                  session_sha256: str, private_directory, media_path,
                                  chunk_size: int = 1024 * 1024,
                                  verify_completion: bool = False) -> UploadDecision:
    """One fresh status probe and at most one reviewed chunk under one claim.

    Requires independently verified OAuth/project, authorization, private
    persistent storage and conservative actual quota costs. Probe costs include
    ownership verification. Both PUT costs are reserved even if no chunk is sent.
    Never starts a new session, automatically retries or records publication.
    A completion response still requires independent receipt and video checks.
    When explicitly opted in, reserve an extra general unit and perform those
    checks within the same claim, including completion found by the initial
    probe. This records only a private upload receipt, not publication.
    """
    if (not isinstance(access_token, str)
            or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,4096}={0,2}', access_token)
            or any(type(v) is not int or not 0 <= v <= 10**9 for v in
                   (probe_general_units, probe_upload_units, chunk_general_units,
                    chunk_upload_units))
            or probe_general_units < 1
            or chunk_general_units + chunk_upload_units < 1
            or type(chunk_size) is not int
            or not 256 * 1024 <= chunk_size <= 4 * 1024 * 1024
            or chunk_size % (256 * 1024)
            or media_path is None or type(verify_completion) is not bool):
        return UploadDecision('blocked_preflight')
    try:
        session_url = load_private_session(private_directory, session_sha256)
    except (ValueError, OSError, TypeError):
        return UploadDecision('reconcile')
    return _execute_reserved_session_action(
        conn, project_id=project_id, attempt_id=attempt_id,
        general_units=probe_general_units + chunk_general_units + int(verify_completion),
        upload_units=probe_upload_units + chunk_upload_units,
        general_limit=general_limit, upload_limit=upload_limit,
        access_token=access_token, expected_channel=expected_channel,
        media_sha256=media_sha256, metadata_sha256=metadata_sha256,
        total=total, session_url=session_url, chunk_spec=(media_path, chunk_size),
        verify_completion=verify_completion)


def prepare_upload_metadata(*, title: str, description: str, category_id: str,
                            privacy: str, made_for_kids: bool,
                            realistic_synthetic_media: bool, paid_placement: bool,
                            notify_subscribers: bool):
    """Build explicit reviewed insert metadata; no OAuth, quota or upload.

    Editorial decisions must come from the reviewed exact asset, never defaults.
    The digest binds the exact canonical body and query settings, including
    subscriber notification intent. A caller must send those same bytes/settings.
    Scheduled publishing and brand-partner linking are intentionally unsupported.
    """
    import hashlib
    import json
    import re
    if (not isinstance(title, str) or not title.strip() or len(title) > 100
            or not isinstance(description, str)
            or not isinstance(category_id, str)
            or not re.fullmatch(r'[1-9][0-9]{0,8}', category_id)
            or privacy not in ('private', 'unlisted', 'public')
            or any(type(v) is not bool for v in (made_for_kids,
                realistic_synthetic_media, paid_placement, notify_subscribers))):
        raise ValueError('invalid reviewed upload metadata')
    try:
        if (len(description.encode('utf-8')) > 5000
                or any(c in title + description for c in '<>')
                or any(ord(c) < 32 and c not in '\n\t' for c in description)
                or any(ord(c) < 32 for c in title)):
            raise ValueError('invalid reviewed upload metadata')
        body = {'snippet': {'title': title, 'description': description,
                            'categoryId': category_id},
                'status': {'privacyStatus': privacy,
                           'selfDeclaredMadeForKids': made_for_kids,
                           'containsSyntheticMedia': realistic_synthetic_media},
                'paidProductPlacementDetails': {'hasPaidProductPlacement': paid_placement}}
        query = {'part': 'snippet,status,paidProductPlacementDetails',
                 'notifySubscribers': 'true' if notify_subscribers else 'false'}
        canonical = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True,
                                              separators=(',', ':'), allow_nan=False).encode('utf-8')
        body_bytes = canonical(body)
        digest = hashlib.sha256(canonical({'body': body, 'query': query})).hexdigest()
    except UnicodeError:
        raise ValueError('invalid reviewed upload metadata') from None
    return body_bytes, query, digest

def prepare_resumable_start_request(*, reviewed_metadata_sha256: str, total: int,
                                    **metadata):
    """Build a fixed MP4 session-initiation request without sending it.

    The caller must verify actual media bytes/length and exact review provenance,
    reserve quota, verify OAuth/channel ownership, and persist a unique start
    intent before transport. Never replay an ambiguous POST automatically.
    This returns no credentials and performs no network or database writes.
    """
    import hmac
    import re
    from urllib.parse import urlencode
    if (not isinstance(reviewed_metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', reviewed_metadata_sha256)
            or type(total) is not int or not 0 < total <= 256 * 1024**3):
        raise ValueError('invalid reviewed upload start')
    body, query, digest = prepare_upload_metadata(**metadata)
    if not hmac.compare_digest(reviewed_metadata_sha256, digest):
        raise ValueError('upload metadata differs from reviewed revision')
    path = '/upload/youtube/v3/videos?' + urlencode({'uploadType': 'resumable', **query})
    return ('POST', path, {'Content-Type': 'application/json; charset=UTF-8',
                          'Content-Length': str(len(body)),
                          'X-Upload-Content-Length': str(total),
                          'X-Upload-Content-Type': 'video/mp4'}, body)


def reserve_upload_start(conn, *, channel: str, media_sha256: str,
                         metadata_sha256: str, total: int, attempt_id: str) -> bool:
    """Persist one irreversible local start intent before any resumable POST.

    This is not authorization or a quota reservation. Caller must verify real
    media/review bytes, credential ownership, quota and exclusive execution.
    A crash or ambiguous response leaves this intent in place for reconciliation;
    a repeat call never authorizes another POST, even with a different attempt.
    Store no token or session URI here. Use the same private durable DB everywhere.
    """
    import sqlite3
    if (not isinstance(channel, str) or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel)
            or not isinstance(media_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(metadata_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', metadata_sha256)
            or not isinstance(attempt_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', attempt_id)
            or type(total) is not int or not 0 < total <= 2**63 - 1):
        raise ValueError('invalid upload start intent')
    if conn.in_transaction:
        return False
    try:
        if not any(row[1] == 'main' and row[2] for row in conn.execute('PRAGMA database_list')):
            return False
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("""CREATE TABLE IF NOT EXISTS youtube_upload_start_intents (
            channel TEXT NOT NULL, media_sha256 TEXT NOT NULL,
            metadata_sha256 TEXT NOT NULL, total INTEGER NOT NULL,
            attempt_id TEXT NOT NULL UNIQUE, PRIMARY KEY(channel, media_sha256)
        )""")
        for table in ('youtube_upload_bindings', 'youtube_upload_receipts'):
            exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone()
            if exists and conn.execute(f'SELECT 1 FROM {table} WHERE channel=? AND media_sha256=? LIMIT 1',
                                       (channel, media_sha256)).fetchone():
                conn.rollback()
                return False
        inserted = conn.execute("""INSERT INTO youtube_upload_start_intents VALUES (?,?,?,?,?)
            ON CONFLICT DO NOTHING""", (channel, media_sha256, metadata_sha256, total, attempt_id)).rowcount
        conn.commit()
        return inserted == 1
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()
        return False


def bind_reserved_start_response(conn, *, channel: str, observed_channel: str,
                                 media_sha256: str, metadata_sha256: str,
                                 total: int, attempt_id: str, status: int,
                                 locations, private_directory=None,
                                 recovery_session_sha256=None) -> bool:
    """Commit hash-only session binding for the exact reserved start intent.

    Only a single valid Location from a successful provider response is
    accepted. Caller independently verifies OAuth ownership and retains the
    session URI in private secure storage before invoking this helper, or pass
    an existing private_directory to retain it under the same DB write lock.
    Ambiguous outcomes leave the original intent fenced; no retry is granted.
    Explicit recovery requires the digest of the original successful response
    independently matched to this exact attempt, not a digest found by scanning
    the directory. It only revalidates and syncs the existing file; no POST replay.
    No network calls, credentials or publication here.
    """
    import sqlite3
    if (recovery_session_sha256 is not None and (private_directory is None
            or not isinstance(recovery_session_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', recovery_session_sha256))):
        return False
    if (type(status) is not int or status != 200
            or not isinstance(locations, (tuple, list)) or len(locations) != 1
            or observed_channel != channel or conn.in_transaction):
        return False
    try:
        session_url = validate_session_url(locations[0])
        if not any(row[1] == 'main' and row[2] for row in conn.execute('PRAGMA database_list')):
            return False
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute("""SELECT metadata_sha256, total, attempt_id
            FROM youtube_upload_start_intents WHERE channel=? AND media_sha256=?""",
            (channel, media_sha256)).fetchone()
        if row is None or tuple(row) != (metadata_sha256, total, attempt_id):
            conn.rollback()
            return False
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='youtube_upload_receipts'").fetchone():
            if conn.execute("""SELECT 1 FROM youtube_upload_receipts
                    WHERE channel=? AND media_sha256=?""", (channel, media_sha256)).fetchone():
                conn.rollback()
                return False
        bind_upload_session(conn, expected_channel=channel, observed_channel=observed_channel,
                            media_sha256=media_sha256, metadata_sha256=metadata_sha256,
                            total=total, session_url=session_url)
        if private_directory is not None:
            import hashlib
            digest = hashlib.sha256(session_url.encode('ascii')).hexdigest()
            if recovery_session_sha256 is not None:
                if recovery_session_sha256 != digest:
                    conn.rollback()
                    return False
                retained = recovery_session_sha256
            else:
                retained = retain_private_session(private_directory, session_url)
            if retained != digest or load_private_session(private_directory, digest,
                    sync=(recovery_session_sha256 is not None)) != session_url:
                conn.rollback()
                return False
        conn.commit()
        return True
    except (sqlite3.Error, ValueError):
        if conn.in_transaction:
            conn.rollback()
        return False


def _private_session_directory(directory):
    """Open an existing operator-provisioned private directory on POSIX."""
    import os
    import stat
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('session directory must be private')
        return fd
    except BaseException:
        os.close(fd)
        raise


def retain_private_session(directory, session_url: str) -> str:
    """Durably retain a validated URI under its digest, without overwriting.

    Requires an existing trusted 0700 directory on private persistent storage;
    parent directories, backups, disk encryption and lifecycle are operator
    responsibilities. URI is plaintext in a 0600 file, not in SQLite or logs.
    No network calls or authorization. A partial write requires reconciliation;
    never replace an existing file or retry the provider's POST on failure.
    """
    import hashlib
    import os
    raw = validate_session_url(session_url).encode('ascii')
    digest = hashlib.sha256(raw).hexdigest()
    try:
        directory_fd = _private_session_directory(directory)
        try:
            fd = os.open(digest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory_fd)
            try:
                os.fchmod(fd, 0o600)
                view = memoryview(raw)
                while view:
                    written = os.write(fd, view)
                    if written <= 0:
                        raise OSError('short write')
                    view = view[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except (OSError, ValueError) as exc:
        raise ValueError('private session retention requires reconciliation') from None
    return digest


def load_private_session(directory, session_sha256: str, *, sync: bool = False) -> str:
    """Read and validate a private URI by its exact expected digest.

    A missing, altered, linked, overly permissive or partial file is a
    reconciliation failure, not permission to initiate another upload.
    Never log or return the URI to a public caller.
    """
    import hashlib
    import hmac
    import os
    import stat
    if not isinstance(session_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', session_sha256):
        raise ValueError('invalid session digest')
    try:
        directory_fd = _private_session_directory(directory)
        try:
            fd = os.open(session_sha256, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory_fd)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                        or not 1 <= info.st_size <= 8192):
                    raise ValueError('invalid private session file')
                with os.fdopen(fd, 'rb', closefd=False) as stream:
                    raw = stream.read(8193)
                if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), session_sha256):
                    raise ValueError('session digest mismatch')
                url = validate_session_url(raw.decode('ascii'))
                if sync:
                    os.fsync(fd)
                    os.fsync(directory_fd)
                return url
            finally:
                os.close(fd)
        finally:
            os.close(directory_fd)
    except (OSError, ValueError, UnicodeError):
        raise ValueError('private session recovery requires reconciliation') from None


def _read_reviewed_media(media_path, *, media_sha256: str, total: int,
                         offset: int = 0, length: int = 0) -> bytes:
    """Check the actual regular file before any upload quota or network use.

    Bounded streaming avoids buffering a video in memory. No symlinks, devices
    or FIFOs. The caller must still use the same verified bytes at transport;
    this preflight is not a persistent file lock or proof of editorial review.
    """
    import hashlib
    import hmac
    import os
    import stat
    if (not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or type(total) is not int or not 0 < total <= 2**63 - 1):
        raise ValueError('invalid reviewed media identity')
    if (type(offset) is not int or type(length) is not int
            or not 0 <= offset <= total or not 0 <= length <= 4 * 1024 * 1024
            or offset + length > total):
        raise ValueError('invalid reviewed media range')
    selected = bytearray()
    try:
        fd = os.open(media_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_size != total:
                raise ValueError('reviewed media mismatch')
            digest = hashlib.sha256()
            remaining = total
            while remaining:
                chunk = os.read(fd, min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError('reviewed media truncated')
                digest.update(chunk)
                pos = total - remaining
                left = max(pos, offset)
                right = min(pos + len(chunk), offset + length)
                if left < right:
                    selected.extend(chunk[left - pos:right - pos])
                remaining -= len(chunk)
            after = os.fstat(fd)
            if (os.read(fd, 1) or
                    (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                    (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or
                    not hmac.compare_digest(digest.hexdigest(), media_sha256)):
                raise ValueError('reviewed media mismatch')
        finally:
            os.close(fd)
    except (OSError, TypeError, AttributeError, ValueError):
        raise ValueError('reviewed media could not be verified') from None
    if len(selected) != length:
        raise ValueError('reviewed media range mismatch')
    return bytes(selected)



def verify_reviewed_media(media_path, *, media_sha256: str, total: int) -> None:
    """Verify the complete file without retaining payload bytes."""
    _read_reviewed_media(media_path, media_sha256=media_sha256, total=total)


def prepare_reviewed_upload_chunk(media_path, *, media_sha256: str, total: int,
                                  decision: UploadDecision, chunk_size: int = 1024 * 1024):
    """Return immutable verified payload and exact headers for a provider offset.

    No network or authorization. Caller must independently authenticate and
    reconcile the bound session, use a fresh provider probe, and send these
    exact bytes without reopening the path or automatically retrying a PUT.
    Full-file hashing per chunk favors integrity over throughput; bound chunk
    memory to 4 MiB and benchmark before production use.
    """
    if (not isinstance(decision, UploadDecision) or decision.action != 'resume'
            or type(total) is not int or total <= 0
            or type(decision.offset) is not int or not 0 <= decision.offset < total
            or decision.video_id is not None
            or type(chunk_size) is not int or not 256 * 1024 <= chunk_size <= 4 * 1024 * 1024
            or chunk_size % (256 * 1024)):
        raise ValueError('invalid reviewed upload chunk')
    start = decision.offset
    length = min(chunk_size, total - start)
    body = _read_reviewed_media(media_path, media_sha256=media_sha256, total=total,
                                offset=start, length=length)
    return {'Content-Type': 'video/mp4', 'Content-Length': str(length),
            'Content-Range': f'bytes {start}-{start + length - 1}/{total}'}, body


def prepare_guarded_upload_start(conn, *, project_id: str, attempt_id: str,
                                 general_limit: int, upload_limit: int,
                                 access_token: str, expected_channel: str,
                                 media_sha256: str, reviewed_metadata_sha256: str,
                                 total: int, media_path, **metadata):
    """Prepare one start request after quota, authenticated ownership and intent.

    This performs at most one channel ownership GET; it never sends the POST.
    The operator must independently verify the OAuth project, actual remaining
    quota and review provenance before calling. Actual media bytes are checked
    before quota reservation. The caller must
    use the same credential and returned request, on the returned quota day,
    without redirects or automatic retries. The durable private DB must be
    shared by all workers. Quota is conservatively burned even when ownership
    or intent admission fails. An uncertain POST must never be replayed.
    """
    if (not isinstance(expected_channel, str)
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', expected_channel)
            or not isinstance(media_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', media_sha256)
            or not isinstance(access_token, str) or not access_token.strip()):
        raise ValueError('invalid guarded upload start')
    request = prepare_resumable_start_request(
        reviewed_metadata_sha256=reviewed_metadata_sha256, total=total, **metadata)
    verify_reviewed_media(media_path, media_sha256=media_sha256, total=total)
    day = _pacific_quota_day()
    # One channels.list and one videos.insert, separate buckets. No quota
    # defaults; caller supplies conservative verified project ceilings.
    if not reserve_reconciliation_quota(conn, project_id=project_id,
            attempt_id=attempt_id, general_units=1, upload_units=1,
            general_limit=general_limit, upload_limit=upload_limit):
        return None
    if _pacific_quota_day() != day:
        return None
    if check_authenticated_channel(access_token=access_token,
            expected_channel=expected_channel) != 'matched_expected_channel':
        return None
    if _pacific_quota_day() != day:
        return None
    if not reserve_upload_start(conn, channel=expected_channel,
            media_sha256=media_sha256, metadata_sha256=reviewed_metadata_sha256,
            total=total, attempt_id=attempt_id):
        return None
    if _pacific_quota_day() != day:
        return None
    return day, request


def execute_guarded_upload_start(conn, *, project_id: str, attempt_id: str,
                                 general_limit: int, upload_limit: int,
                                 access_token: str, expected_channel: str,
                                 media_sha256: str, reviewed_metadata_sha256: str,
                                 total: int, media_path, private_directory, **metadata) -> str:
    """Initiate one reviewed resumable session and retain its binding privately.

    Operator must establish authorization, reviewed asset and actual project
    quota before calling. This is an isolated transport, not a scheduler or
    publication. No video bytes are sent here. All uncertain outcomes remain
    fenced by the durable start intent; never replay a POST to recover.
    """
    import http.client
    import os
    if (not isinstance(access_token, str)
            or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,4096}={0,2}', access_token)):
        return 'blocked_preflight'
    try:
        directory_fd = _private_session_directory(private_directory)
        os.close(directory_fd)
    except (OSError, ValueError, TypeError):
        return 'blocked_preflight'
    prepared = prepare_guarded_upload_start(
        conn, project_id=project_id, attempt_id=attempt_id,
        general_limit=general_limit, upload_limit=upload_limit,
        access_token=access_token, expected_channel=expected_channel,
        media_sha256=media_sha256, reviewed_metadata_sha256=reviewed_metadata_sha256,
        total=total, media_path=media_path, **metadata)
    if prepared is None:
        return 'blocked_or_reconcile'
    day, (method, path, headers, body) = prepared
    if _pacific_quota_day() != day:
        return 'reconcile_start'
    connection = None
    try:
        connection = http.client.HTTPSConnection('www.googleapis.com', timeout=10)
        if _pacific_quota_day() != day:
            return 'reconcile_start'
        connection.request(method, path, body=body,
                           headers={**headers, 'Authorization': 'Bearer ' + access_token,
                                    'Accept-Encoding': 'identity'})
        response = connection.getresponse()
        if response.status != 200:
            return 'reconcile_start'
        response_headers = response.getheaders()
        if any(name.lower() == 'range' for name, _ in response_headers):
            return 'reconcile_start'
        locations = [value for name, value in response_headers if name.lower() == 'location']
        if not bind_reserved_start_response(
                conn, channel=expected_channel, observed_channel=expected_channel,
                media_sha256=media_sha256, metadata_sha256=reviewed_metadata_sha256,
                total=total, attempt_id=attempt_id, status=response.status,
                locations=locations, private_directory=private_directory):
            return 'reconcile_start'
        return 'session_bound'
    except (OSError, http.client.HTTPException, ValueError):
        return 'reconcile_start'
    finally:
        if connection is not None:
            try:
                connection.close()
            except (OSError, http.client.HTTPException):
                pass


def verify_reviewed_video_metadata(*, expected_id: str, expected_channel: str,
                                  reviewed_metadata_sha256: str,
                                  response: dict, **metadata) -> str:
    """Compare readable owner-authorized video metadata with the exact review.

    Use a receipt-bound expected ID/channel and a fresh authenticated videos.list
    result with snippet,status,processingDetails,paidProductPlacementDetails.
    This is offline classification, not proof of response provenance, media
    identity, playback or publication. The caller must separately reconcile
    the receipt and actual provider response. containsSyntheticMedia is echoed
    by write responses but is not returned by videos.list; notifySubscribers is
    a request setting, not readable proof of notification. Neither is certified
    here. The reviewed digest still binds both settings. Never retry an upload
    or change privacy based on a mismatch or missing field.
    """
    import hmac
    import json
    body, _, digest = prepare_upload_metadata(**metadata)
    if (not isinstance(reviewed_metadata_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}', reviewed_metadata_sha256)
            or not hmac.compare_digest(digest, reviewed_metadata_sha256)):
        raise ValueError('video metadata differs from reviewed revision')
    result = verify_video_resource(expected_id=expected_id,
                                   expected_channel=expected_channel,
                                   response=response)
    if result not in ('wait_processing', 'processed_nonpublic', 'provider_reports_public'):
        return result
    expected = json.loads(body)
    observed = response['items'][0]
    snippet = observed['snippet']
    status = observed['status']
    placement = observed.get('paidProductPlacementDetails')
    for field in ('title', 'description', 'categoryId'):
        if (type(snippet.get(field)) is not str
                or snippet[field] != expected['snippet'][field]):
            return 'metadata_mismatch_or_unverified'
    if (status.get('privacyStatus') != expected['status']['privacyStatus']
            or 'publishAt' in status
            or status.get('selfDeclaredMadeForKids') is not metadata['made_for_kids']
            or status.get('madeForKids') is not metadata['made_for_kids']
            or not isinstance(placement, dict)
            or placement.get('hasPaidProductPlacement') is not metadata['paid_placement']):
        return 'metadata_mismatch_or_unverified'
    if result == 'wait_processing':
        return result
    return 'reviewed_readable_metadata_matched'

