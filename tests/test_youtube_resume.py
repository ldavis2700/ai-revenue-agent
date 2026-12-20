import unittest
from youtube_resume import interpret_status, UploadDecision, validate_session_url

class ResumeTests(unittest.TestCase):
    def test_all_partial_offsets(self):
        for total in range(1, 101):
            self.assertEqual(interpret_status(308, total).offset, 0)
            for end in range(total-1):
                self.assertEqual(interpret_status(308,total,f'bytes=0-{end}'), UploadDecision('resume',end+1))
            self.assertEqual(interpret_status(308,total,f'bytes=0-{total-1}').action,'reconcile')
    def test_malformed(self):
        for header in ('','bytes=1-2','bytes=0--1','bytes=0-100','bytes=0-1,3-4','bytes=0-1\n','bytes=0-999999999999999999999'):
            self.assertEqual(interpret_status(308,10,header).action,'reconcile')
    def test_expired_and_retry(self):
        for status in (404,410):
            self.assertEqual(interpret_status(status,10).action,'reconcile_expired_session')
        for status in (429,500,502,503,504):
            self.assertEqual(interpret_status(status,10).action,'backoff_then_probe')
    def test_receipt_not_publication(self):
        for status in (200,201):
            self.assertEqual(interpret_status(status,10,video_id='abcDEF_123-').action,'verify_channel_and_processing')
            self.assertEqual(interpret_status(status,10).action,'reconcile')
    def test_invalid_length(self):
        for total in (0,-1,True,1.5):
            with self.assertRaises(ValueError): interpret_status(308,total)
    def test_authorization(self):
        for status in (401,403):
            self.assertEqual(interpret_status(status,10).action,'blocked_authorization_or_quota')


    def test_session_endpoint_allowlist(self):
        good = ('https://www.googleapis.com/upload/youtube/v3/videos'
                '?uploadType=resumable&upload_id=example_123&part=snippet,status,contentDetails')
        self.assertEqual(validate_session_url(good), good)
        for bad in (
            good.replace('https:', 'http:'),
            good.replace('www.googleapis.com', 'www.googleapis.com.evil.example'),
            good.replace('www.googleapis.com', 'www.googleapis.com@evil.example'),
            good.replace('www.googleapis.com', 'evil.example@www.googleapis.com'),
            good.replace('www.googleapis.com', 'www.googleapis.com:443'),
            good.replace('/upload/', '/%75pload/'),
            good.replace('/videos?', '/videos/../videos?'),
            good.replace('resumable', 'multipart'),
            good.replace('example_123', ''),
            good + '&upload_id=duplicate',
            good + '&uploadType=resumable',
            good + '#fragment',
            good + '\\evil',
            good + '\n',
            ' ' + good,
            None,
        ):
            with self.subTest(case=type(bad).__name__):
                with self.assertRaisesRegex(ValueError, '^invalid upload session endpoint$'):
                    validate_session_url(bad)


    def test_binding_persists_and_rejects_conflicts(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from youtube_resume import bind_upload_session
        channel = 'UC' + 'a' * 22
        args = dict(expected_channel=channel, observed_channel=channel,
                    media_sha256='a' * 64, metadata_sha256='b' * 64, total=123,
                    session_url='https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=secret_123')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'private.sqlite'
            with sqlite3.connect(path) as conn:
                bind_upload_session(conn, **args)
            conn.close()
            with sqlite3.connect(path) as conn:
                bind_upload_session(conn, **args)
                for changes in (
                    dict(observed_channel='UC' + 'c' * 22),
                    dict(metadata_sha256='c' * 64),
                    dict(total=124),
                    dict(session_url=args['session_url'] + '4'),
                    dict(media_sha256='d' * 64),
                    dict(expected_channel='UC' + 'c' * 22, observed_channel='UC' + 'c' * 22),
                    dict(total=True),
                ):
                    with self.subTest(changes=list(changes)):
                        with self.assertRaisesRegex(ValueError, r'^(invalid upload binding|upload binding conflict)$'):
                            bind_upload_session(conn, **dict(args, **changes))
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_upload_bindings').fetchone()[0], 1)
            conn.close()
            self.assertNotIn(b'secret_123', path.read_bytes())


    def test_receipt_requires_binding_and_is_immutable(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from youtube_resume import bind_upload_session, record_upload_receipt
        channel = 'UC' + 'a' * 22
        bind = dict(expected_channel=channel, observed_channel=channel,
                    media_sha256='a' * 64, metadata_sha256='b' * 64, total=123,
                    session_url='https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=secret_123')
        receipt = dict(channel=channel, observed_channel=channel,
                       media_sha256=bind['media_sha256'], metadata_sha256=bind['metadata_sha256'],
                       session_url=bind['session_url'], video_id='abcDEF_123-')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'private.sqlite'
            with sqlite3.connect(path) as conn:
                with self.assertRaises(ValueError):
                    record_upload_receipt(conn, **receipt)
                bind_upload_session(conn, **bind)
                for changes in (
                    dict(observed_channel='UC' + 'z' * 22),
                    dict(metadata_sha256='c' * 64),
                    dict(media_sha256='c' * 64),
                    dict(session_url=bind['session_url'] + '4'),
                    dict(video_id='bad'),
                ):
                    with self.assertRaises(ValueError):
                        record_upload_receipt(conn, **dict(receipt, **changes))
                record_upload_receipt(conn, **receipt)
            conn.close()
            with sqlite3.connect(path) as conn:
                record_upload_receipt(conn, **receipt)
                with self.assertRaises(ValueError):
                    record_upload_receipt(conn, **dict(receipt, video_id='abcDEF_124-'))
                other = dict(bind, media_sha256='d' * 64, session_url=bind['session_url'] + '5')
                bind_upload_session(conn, **other)
                with self.assertRaises(ValueError):
                    record_upload_receipt(conn, **dict(receipt, media_sha256=other['media_sha256'],
                                                       session_url=other['session_url']))
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_upload_receipts').fetchone()[0], 1)
            conn.close()
            self.assertNotIn(b'secret_123', path.read_bytes())



    def test_provider_video_status_is_not_publication_receipt(self):
        from youtube_resume import verify_video_resource
        channel = 'UC' + 'a' * 22
        vid = 'abcDEF_123-'
        def check(items):
            return verify_video_resource(expected_id=vid, expected_channel=channel,
                                         response={'items': items})
        def item(upload='processed', privacy='public', phase='succeeded', **changes):
            return dict({'id': vid, 'snippet': {'channelId': channel},
                         'status': {'uploadStatus': upload, 'privacyStatus': privacy},
                         'processingDetails': {'processingStatus': phase}}, **changes)
        self.assertEqual(check([item()]), 'provider_reports_public')
        good = {'items': [item()], 'pageInfo': {'totalResults': 1}}
        self.assertEqual(verify_video_resource(expected_id=vid, expected_channel=channel,
                                               response=good), 'provider_reports_public')
        for bad in (dict(good, error={}), dict(good, nextPageToken='other'),
                    dict(good, prevPageToken='other'), dict(good, pageInfo=[]),
                    dict(good, pageInfo={'totalResults': 0}),
                    dict(good, pageInfo={'totalResults': 2}),
                    dict(good, pageInfo={'totalResults': True})):
            self.assertEqual(verify_video_resource(expected_id=vid, expected_channel=channel,
                                                   response=bad), 'reconcile')
        for privacy in ('private', 'unlisted'):
            self.assertEqual(check([item(privacy=privacy)]), 'processed_nonpublic')
        self.assertEqual(check([item(upload='uploaded', phase='processing')]), 'wait_processing')
        for upload in ('failed', 'rejected', 'deleted'):
            self.assertEqual(check([item(upload=upload)]), 'blocked_provider_failure')
        for phase in ('failed', 'terminated'):
            self.assertEqual(check([item(phase=phase)]), 'blocked_provider_failure')
        for items in ([], [item(), item()], [None], [item(id='bad')],
                      [item(snippet={'channelId': 'UC' + 'b' * 22})],
                      [item(status=None)], [item(processingDetails=None)],
                      [item(privacy='unknown')], [item(upload='uploaded')],
                      [item(phase='unknown')]):
            with self.subTest(items=items):
                self.assertEqual(check(items), 'reconcile')
        with self.assertRaises(ValueError):
            verify_video_resource(expected_id='bad', expected_channel=channel, response={})

    def test_owned_channel_response_fails_closed(self):
        from youtube_resume import verify_owned_channel
        channel = 'UC' + 'a' * 22
        good = {'items': [{'id': channel}], 'pageInfo': {'totalResults': 1}}
        self.assertEqual(verify_owned_channel(expected_channel=channel, response=good),
                         'matched_expected_channel')
        for bad in (None, {}, {'items': []}, {'items': [None]},
                    {'items': [{'id': 'UC' + 'b' * 22}]},
                    {'items': good['items'] * 2},
                    dict(good, nextPageToken='other'), dict(good, prevPageToken='other'),
                    dict(good, error={}), dict(good, pageInfo={'totalResults': 2}),
                    dict(good, pageInfo={'totalResults': True}),
                    dict(good, pageInfo=[])):
            with self.subTest(response=bad):
                self.assertEqual(verify_owned_channel(expected_channel=channel, response=bad),
                                 'blocked_channel_verification')
        with self.assertRaises(ValueError):
            verify_owned_channel(expected_channel='bad', response=good)

    def test_authenticated_channel_transport(self):
        import json
        import http.client
        from unittest.mock import patch
        from youtube_resume import check_authenticated_channel
        channel = 'UC' + 'a' * 22
        token = 'fictional-test-token'
        good = json.dumps({'items': [{'id': channel}]}).encode()
        with patch('http.client.HTTPSConnection') as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = good
            self.assertEqual(check_authenticated_channel(access_token=token, expected_channel=channel),
                             'matched_expected_channel')
            connect.assert_called_once_with('www.googleapis.com', timeout=10)
            conn.request.assert_called_once_with('GET', '/youtube/v3/channels?part=id&mine=true',
                headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                         'Accept-Encoding': 'identity'})
            response.read.assert_called_once_with(65537)
            conn.close.assert_called_once()
            for status in (301, 302, 307, 308, 401, 403, 429, 500):
                response.status = status
                response.read.reset_mock()
                self.assertEqual(check_authenticated_channel(access_token=token, expected_channel=channel),
                                 'blocked_channel_verification')
                response.read.assert_not_called()
            response.status = 200
            for body in (b'x' * 65537, b'not json', b'\xff', b'[]',
                         b'{"items":[],"items": []}',
                         json.dumps({'items': [{'id': 'UC' + 'b' * 22}]}).encode()):
                response.read.return_value = body
                self.assertEqual(check_authenticated_channel(access_token=token, expected_channel=channel),
                                 'blocked_channel_verification')
            conn.request.side_effect = http.client.HTTPException('fictional secret')
            self.assertEqual(check_authenticated_channel(access_token=token, expected_channel=channel),
                             'blocked_channel_verification')
            connect.reset_mock()
            for invalid in ('', None, 'bad\nheader', 'a'*4097):
                self.assertEqual(check_authenticated_channel(access_token=invalid, expected_channel=channel),
                                 'blocked_channel_verification')
            connect.assert_not_called()


    def test_authenticated_video_transport(self):
        import json
        from unittest.mock import patch
        from youtube_resume import check_authenticated_video
        channel = 'UC' + 'a' * 22
        vid = 'abcDEF_123-'
        token = 'fictional-test-token'
        args = dict(access_token=token, expected_channel=channel, expected_id=vid)
        item = {'id': vid, 'snippet': {'channelId': channel},
                'status': {'uploadStatus': 'processed', 'privacyStatus': 'public'},
                'processingDetails': {'processingStatus': 'succeeded'}}
        good = json.dumps({'items': [item]}).encode()
        with patch('http.client.HTTPSConnection') as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = good
            self.assertEqual(check_authenticated_video(**args), 'provider_reports_public')
            connect.assert_called_once_with('www.googleapis.com', timeout=10)
            conn.request.assert_called_once_with('GET',
                '/youtube/v3/videos?part=snippet%2Cstatus%2CprocessingDetails&id=' + vid,
                headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                         'Accept-Encoding': 'identity'})
            conn.close.assert_called_once()
            for status in (302, 401, 403, 404, 429, 500):
                response.status = status
                response.read.reset_mock()
                self.assertEqual(check_authenticated_video(**args), 'reconcile')
                response.read.assert_not_called()
            response.status = 200
            for body in (b'x' * 65537, b'not json', b'{"items":[],"items":[]}',
                         good[:-1] + b',"extra":NaN}',
                         json.dumps({'items': [dict(item, id='abcDEF_124-')]}).encode(),
                         json.dumps({'items': [dict(item, snippet={'channelId': 'UC' + 'b' * 22})]}).encode()):
                response.read.return_value = body
                self.assertEqual(check_authenticated_video(**args), 'reconcile')
            response.read.return_value = json.dumps({'items': [
                dict(item, status={'uploadStatus': 'uploaded', 'privacyStatus': 'private'},
                     processingDetails={'processingStatus': 'processing'})]}).encode()
            self.assertEqual(check_authenticated_video(**args), 'wait_processing')
            connect.reset_mock()
            self.assertEqual(check_authenticated_video(**dict(args, access_token='bad\nheader')), 'reconcile')
            with self.assertRaises(ValueError):
                check_authenticated_video(**dict(args, expected_id='a&part=bad'))
            connect.assert_not_called()



    def test_reconcile_recorded_upload_same_credential_and_exact_receipt(self):
        import sqlite3
        from unittest.mock import patch
        from youtube_resume import reconcile_recorded_upload, bind_upload_session, record_upload_receipt
        channel, token = 'UC' + 'a' * 22, 'fictional-test-token'
        media, metadata, video = 'a' * 64, 'b' * 64, 'abcDEF_123-'
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        args = dict(access_token=token, expected_channel=channel,
                    media_sha256=media, metadata_sha256=metadata)
        conn = sqlite3.connect(':memory:')
        with patch('youtube_resume.check_authenticated_channel') as owner, \
                patch('youtube_resume.check_authenticated_video') as status:
            self.assertEqual(reconcile_recorded_upload(conn, **args), 'reconcile')
            owner.assert_not_called()
            bind_upload_session(conn, expected_channel=channel, observed_channel=channel,
                                media_sha256=media, metadata_sha256=metadata, total=100,
                                session_url=session)
            self.assertEqual(reconcile_recorded_upload(conn, **args), 'reconcile')
            owner.assert_not_called()
            record_upload_receipt(conn, channel=channel, media_sha256=media,
                                  metadata_sha256=metadata, session_url=session,
                                  video_id=video, observed_channel=channel)
            self.assertEqual(reconcile_recorded_upload(conn, **args), 'reconcile')
            owner.assert_not_called()
            status.assert_not_called()
            conn.commit()
            self.assertEqual(reconcile_recorded_upload(conn, **dict(args, metadata_sha256='c'*64)), 'reconcile')
            self.assertEqual(reconcile_recorded_upload(conn, **dict(args, media_sha256='d'*64)), 'reconcile')
            owner.assert_not_called()
            owner.return_value = 'blocked_channel_verification'
            self.assertEqual(reconcile_recorded_upload(conn, **args), 'blocked_channel_verification')
            status.assert_not_called()
            owner.assert_called_once_with(access_token=token, expected_channel=channel)
            owner.return_value = 'matched_expected_channel'
            for result in ('wait_processing', 'processed_nonpublic', 'provider_reports_public', 'reconcile'):
                status.return_value = result
                self.assertEqual(reconcile_recorded_upload(conn, **args), result)
                status.assert_called_with(access_token=token, expected_id=video, expected_channel=channel)
            self.assertEqual(status.call_count, 4)
            # A receipt may change while the external ownership check runs.
            status.reset_mock()
            def changed_receipt(**kwargs):
                conn.execute("UPDATE youtube_upload_receipts SET video_id=?",
                             ('abcDEF_124-',))
                conn.commit()
                return 'matched_expected_channel'
            owner.side_effect = changed_receipt
            self.assertEqual(reconcile_recorded_upload(conn, **args), 'reconcile')
            status.assert_not_called()
            before = conn.total_changes
            with self.assertRaises(ValueError):
                reconcile_recorded_upload(conn, **dict(args, media_sha256='bad'))
            self.assertEqual(conn.total_changes, before)
            conn.close()




    def test_status_probe_requires_committed_matching_binding_and_no_receipt(self):
        import sqlite3
        from youtube_resume import (prepare_status_probe, bind_upload_session,
                                    record_upload_receipt)
        ch = 'UC' + 'a'*22
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        args = dict(expected_channel=ch, media_sha256='a'*64,
                    metadata_sha256='b'*64, total=123, session_url=session)
        conn = sqlite3.connect(':memory:')
        self.assertIsNone(prepare_status_probe(conn, **args))
        bind_upload_session(conn, observed_channel=ch, **args)
        self.assertIsNone(prepare_status_probe(conn, **args))
        conn.commit()
        before = conn.total_changes
        self.assertEqual(prepare_status_probe(conn, **args),
                         ('PUT', '/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional',
                          {'Content-Length': '0', 'Content-Range': 'bytes */123'}, b''))
        for change in (dict(total=124), dict(media_sha256='c'*64),
                       dict(metadata_sha256='c'*64), dict(session_url=session+'2'),
                       dict(expected_channel='UC'+'b'*22)):
            self.assertIsNone(prepare_status_probe(conn, **dict(args, **change)))
        with self.assertRaises(ValueError):
            prepare_status_probe(conn, **dict(args, session_url='https://example.com/'))
        self.assertEqual(conn.total_changes, before)
        record_upload_receipt(conn, channel=ch, observed_channel=ch,
                              media_sha256=args['media_sha256'],
                              metadata_sha256=args['metadata_sha256'],
                              session_url=session, video_id='abcDEF_123-')
        conn.commit()
        self.assertIsNone(prepare_status_probe(conn, **args))
        conn.close()




    def test_execute_status_probe_transport(self):
        import sqlite3
        import http.client
        from unittest.mock import patch
        from youtube_resume import bind_upload_session, execute_status_probe, UploadDecision
        channel = 'UC' + 'a'*22
        token = 'fictional-test-token'
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        args = dict(expected_channel=channel, media_sha256='a'*64,
                    metadata_sha256='b'*64, total=123, session_url=session)
        db = sqlite3.connect(':memory:')
        with patch('youtube_resume.check_authenticated_channel') as owner, \
                patch('http.client.HTTPSConnection') as connect:
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('reconcile'))
            owner.assert_not_called()
            connect.assert_not_called()
            bind_upload_session(db, observed_channel=channel, **args)
            db.commit()
            owner.return_value = 'blocked_channel_verification'
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('blocked_channel_verification'))
            connect.assert_not_called()
            owner.return_value = 'matched_expected_channel'
            connection = connect.return_value
            response = connection.getresponse.return_value
            response.status = 308
            response.getheaders.return_value = [('Range', 'bytes=0-23')]
            before = db.total_changes
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('resume', 24))
            connect.assert_called_once_with('www.googleapis.com', timeout=10)
            connection.request.assert_called_once_with('PUT',
                '/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional',
                body=b'', headers={'Content-Length': '0', 'Content-Range': 'bytes */123',
                    'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                    'Accept-Encoding': 'identity'})
            response.read.assert_not_called()
            connection.close.assert_called_once()
            for headers in ([('Range','bytes=0-23'),('range','bytes=0-24')],
                            [('Location','https://example.com/')], [('Range','bytes=0-122')]):
                response.getheaders.return_value = headers
                self.assertEqual(execute_status_probe(db, access_token=token, **args),
                                 UploadDecision('reconcile'))
            response.getheaders.return_value = []
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('resume', 0))
            response.status = 201
            response.read.return_value = b'{"id":"abcDEF_123-"}'
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('verify_channel_and_processing', video_id='abcDEF_123-'))
            for bad in (b'{"id":"abcDEF_123-","id":"abcDEF_124-"}', b'x'*65537, b'[]'):
                response.read.return_value = bad
                self.assertEqual(execute_status_probe(db, access_token=token, **args),
                                 UploadDecision('reconcile'))
            for status, action in ((302,'reconcile'),(403,'blocked_authorization_or_quota'),
                                   (404,'reconcile_expired_session'),(503,'backoff_then_probe')):
                response.status = status
                self.assertEqual(execute_status_probe(db, access_token=token, **args),
                                 UploadDecision(action))
            connection.request.side_effect = http.client.HTTPException('fictional secret')
            self.assertEqual(execute_status_probe(db, access_token=token, **args),
                             UploadDecision('reconcile'))
            self.assertEqual(db.total_changes, before)
        db.close()

    def test_probe_and_video_results_invalidated_by_mid_request_changes(self):
        import sqlite3
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, record_upload_receipt,
                                    execute_status_probe, reconcile_recorded_upload, UploadDecision)
        channel = 'UC' + 'a'*22
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        args = dict(expected_channel=channel, media_sha256='a'*64,
                    metadata_sha256='b'*64, total=123, session_url=session)
        db = sqlite3.connect(':memory:')
        bind_upload_session(db, observed_channel=channel, **args)
        db.commit()
        receipt = dict(channel=channel, observed_channel=channel,
                       media_sha256=args['media_sha256'], metadata_sha256=args['metadata_sha256'],
                       session_url=session, video_id='abcDEF_123-')
        def receipt_arrived(*unused):
            record_upload_receipt(db, **receipt)
            db.commit()
            return UploadDecision('resume', 24)
        with patch('youtube_resume.check_authenticated_channel', return_value='matched_expected_channel'), \
                patch('youtube_resume._send_status_probe', side_effect=receipt_arrived):
            self.assertEqual(execute_status_probe(db, access_token='fictional-token', **args),
                             UploadDecision('reconcile'))
        def changed_video(**unused):
            db.execute("UPDATE youtube_upload_receipts SET video_id=?", ('abcDEF_124-',))
            db.commit()
            return 'provider_reports_public'
        with patch('youtube_resume.check_authenticated_channel', return_value='matched_expected_channel'), \
                patch('youtube_resume.check_authenticated_video', side_effect=changed_video):
            self.assertEqual(reconcile_recorded_upload(db, access_token='fictional-token',
                expected_channel=channel, media_sha256=args['media_sha256'],
                metadata_sha256=args['metadata_sha256']), 'reconcile')
        db.close()



    def test_quota_reservation_persists_and_never_replays(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import reserve_reconciliation_quota
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'quota.sqlite'
            db = sqlite3.connect(path)
            def reserve(attempt, general=1, upload=1, glimit=3, ulimit=2, project='project-a'):
                return reserve_reconciliation_quota(db, project_id=project, attempt_id=attempt,
                    general_units=general, upload_units=upload, general_limit=glimit, upload_limit=ulimit)
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-15'):
                self.assertTrue(reserve('attempt1'))
                self.assertFalse(reserve('attempt1'))
                self.assertTrue(reserve('attempt2'))
                self.assertFalse(reserve('attempt3', glimit=100, ulimit=100))
                self.assertTrue(reserve('read3', upload=0))
                self.assertFalse(reserve('read4', upload=0))
                self.assertTrue(reserve('attempt1', project='project-b'))
                db.close()
                db = sqlite3.connect(path)
                self.assertFalse(reserve('attempt4', glimit=100, ulimit=100))
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-16'):
                self.assertFalse(reserve('attempt1'))
                self.assertTrue(reserve('next-day'))
                self.assertFalse(reserve('lower-cap', glimit=0))
                self.assertFalse(reserve('raised-cap', glimit=100))
                db.execute('BEGIN')
                self.assertFalse(reserve('uncommitted'))
                self.assertTrue(db.in_transaction)
                db.rollback()
                for bad in (True, -1, 1.5):
                    with self.assertRaises(ValueError): reserve('bad', general=bad)
            db.close()

    def test_quota_reservation_rejects_ephemeral_main_database(self):
        import sqlite3
        from youtube_resume import reserve_reconciliation_quota
        args = dict(project_id='project-a', attempt_id='ephemeral',
                    general_units=1, upload_units=1, general_limit=2, upload_limit=2)
        for target in (':memory:', '', 'file:quota?mode=memory&cache=shared'):
            with sqlite3.connect(target, uri=True) as db:
                self.assertFalse(reserve_reconciliation_quota(db, **args))
                self.assertFalse(db.in_transaction)
                self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE 'youtube_quota_%'").fetchone()[0], 0)

    def test_quota_midnight_and_competing_connection_fail_closed(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import reserve_reconciliation_quota
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'quota.sqlite'
            a = sqlite3.connect(path)
            b = sqlite3.connect(path, timeout=0)
            args = dict(project_id='project-a', general_units=1, upload_units=1,
                        general_limit=1, upload_limit=1)
            with patch('youtube_resume._pacific_quota_day', side_effect=['2026-12-15','2026-12-15','2026-12-16']):
                self.assertFalse(reserve_reconciliation_quota(a, attempt_id='midnight', **args))
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-16'):
                a.execute('BEGIN IMMEDIATE')
                self.assertFalse(reserve_reconciliation_quota(b, attempt_id='locked', **args))
                a.rollback()
                self.assertTrue(reserve_reconciliation_quota(b, attempt_id='new', **args))
                self.assertFalse(reserve_reconciliation_quota(a, attempt_id='another', **args))
                self.assertFalse(reserve_reconciliation_quota(a, attempt_id='midnight', **args))
            a.close()
            b.close()


    def test_reserved_status_probe_requires_channel_lookup_quota(self):
        import sqlite3
        from contextlib import closing
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import bind_upload_session, execute_reserved_status_probe
        channel = 'UC' + 'a'*22
        binding = dict(expected_channel=channel, media_sha256='a'*64,
                       metadata_sha256='b'*64, total=123,
                       session_url='https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional')
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / 'probe.sqlite')) as db:
                bind_upload_session(db, observed_channel=channel, **binding)
                db.commit()
                with patch('youtube_resume.execute_status_probe') as transport:
                    for invalid in (0, -1, True, 1.5):
                        with self.subTest(general_units=invalid):
                            with self.assertRaisesRegex(ValueError, 'channel verification requires general quota'):
                                execute_reserved_status_probe(db, project_id='project-a',
                                    attempt_id='missing-general-quota', general_units=invalid,
                                    upload_units=1, general_limit=2, upload_limit=1,
                                    access_token='fictional-token', **binding)
                    transport.assert_not_called()
                self.assertFalse(db.in_transaction)
                self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name IN ('youtube_probe_claims','youtube_quota_attempts')").fetchone()[0], 0)

    def test_reserved_status_probe_exclusion_and_budget(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import bind_upload_session, execute_reserved_status_probe
        channel = 'UC' + 'a'*22
        binding = dict(expected_channel=channel, media_sha256='a'*64,
                       metadata_sha256='b'*64, total=123,
                       session_url='https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional')
        args = dict(binding, project_id='project-a', general_units=2, upload_units=1,
                    general_limit=2, upload_limit=1, access_token='fictional-token')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'probe.sqlite'
            a = sqlite3.connect(path)
            b = sqlite3.connect(path)
            bind_upload_session(a, observed_channel=channel, **binding)
            a.commit()
            def provider(**unused):
                return UploadDecision('resume', 24)
            def nested(*unused, **kwargs):
                self.assertEqual(execute_reserved_status_probe(b, attempt_id='second', **args),
                                 UploadDecision('reconcile'))
                return provider()
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-15'), \
                    patch('youtube_resume.execute_status_probe', side_effect=nested) as transport:
                self.assertEqual(execute_reserved_status_probe(a, attempt_id='first', **args),
                                 UploadDecision('resume', 24))
                self.assertEqual(execute_reserved_status_probe(a, attempt_id='first', **args),
                                 UploadDecision('reconcile'))
                self.assertEqual(execute_reserved_status_probe(a, attempt_id='third', **args),
                                 UploadDecision('reconcile'))
                self.assertEqual(transport.call_count, 1)
                self.assertEqual(a.execute('SELECT count(*) FROM youtube_probe_claims').fetchone()[0], 0)
                self.assertEqual(a.execute('SELECT count(*) FROM youtube_quota_attempts').fetchone()[0], 1)
                # Simulate a committed claim left by an interrupted process.
                a.execute('INSERT INTO youtube_probe_claims VALUES (?,?,?)',
                          (channel, binding['media_sha256'], 'crashed'))
                a.commit()
                self.assertEqual(execute_reserved_status_probe(b, attempt_id='fourth', **args),
                                 UploadDecision('reconcile'))
                self.assertEqual(transport.call_count, 1)
                self.assertEqual(a.execute('SELECT attempt_id FROM youtube_probe_claims').fetchone()[0], 'crashed')
            a.close()
            b.close()
        db = sqlite3.connect(':memory:')
        bind_upload_session(db, observed_channel=channel, **binding)
        db.commit()
        with patch('youtube_resume.execute_status_probe') as transport:
            self.assertEqual(execute_reserved_status_probe(db, attempt_id='memory', **args),
                             UploadDecision('reconcile'))
            transport.assert_not_called()
        db.close()

    def test_guarded_probe_stops_after_midnight_ownership_read(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import bind_upload_session, execute_reserved_status_probe
        channel = 'UC' + 'a'*22
        binding = dict(expected_channel=channel, media_sha256='a'*64,
                       metadata_sha256='b'*64, total=123,
                       session_url='https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional')
        with tempfile.TemporaryDirectory() as directory:
            db = sqlite3.connect(Path(directory) / 'probe.sqlite')
            bind_upload_session(db, observed_channel=channel, **binding)
            db.commit()
            day = ['2026-12-15']
            def ownership(**unused):
                day[0] = '2026-12-16'
                return 'matched_expected_channel'
            with patch('youtube_resume._pacific_quota_day', side_effect=lambda: day[0]), \
                    patch('youtube_resume.check_authenticated_channel', side_effect=ownership) as check, \
                    patch('youtube_resume._send_status_probe') as transport:
                self.assertEqual(execute_reserved_status_probe(db,
                    project_id='project-a', attempt_id='midnight', general_units=2,
                    upload_units=1, general_limit=2, upload_limit=1,
                    access_token='fictional-token', **binding), UploadDecision('reconcile'))
                check.assert_called_once()
                transport.assert_not_called()
                self.assertEqual(db.execute('SELECT quota_day FROM youtube_quota_attempts').fetchall(),
                                 [('2026-12-15',)])
                self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone()[0], 0)
            db.close()

class MetadataTests(unittest.TestCase):
    def test_all_explicit_review_combinations(self):
        import json, itertools
        from youtube_resume import prepare_upload_metadata
        hashes = set()
        for privacy, kids, synthetic, paid, notify in itertools.product(
                ('private', 'unlisted', 'public'), *[(False, True)]*4):
            args = dict(title='Test', description='Original example', category_id='27',
                        privacy=privacy, made_for_kids=kids,
                        realistic_synthetic_media=synthetic, paid_placement=paid,
                        notify_subscribers=notify)
            raw, query, digest = prepare_upload_metadata(**args)
            body = json.loads(raw)
            self.assertEqual(body['status'], dict(privacyStatus=privacy,
                selfDeclaredMadeForKids=kids, containsSyntheticMedia=synthetic))
            self.assertIs(body['paidProductPlacementDetails']['hasPaidProductPlacement'], paid)
            self.assertEqual(query['notifySubscribers'], str(notify).lower())
            self.assertEqual(prepare_upload_metadata(**args), (raw, query, digest))
            hashes.add(digest)
        self.assertEqual(len(hashes), 48)

    def test_unknown_and_invalid_decisions_fail_closed(self):
        from youtube_resume import prepare_upload_metadata
        args = dict(title='Test', description='Original example', category_id='27',
                    privacy='private', made_for_kids=False, realistic_synthetic_media=False,
                    paid_placement=False, notify_subscribers=False)
        for key in ('made_for_kids','realistic_synthetic_media','paid_placement','notify_subscribers'):
            for value in (None, 0, 'false', 1):
                with self.assertRaises(ValueError):
                    prepare_upload_metadata(**dict(args, **{key:value}))
            incomplete = dict(args); del incomplete[key]
            with self.assertRaises(TypeError): prepare_upload_metadata(**incomplete)
        for changes in (dict(privacy=None),dict(privacy='scheduled'),dict(title=' '),
                        dict(title='x'*101),dict(title='bad\nline'),dict(category_id='0'),
                        dict(description='é'*2501),dict(description='<tag>'),
                        dict(description='bad\x00text'),dict(description='\ud800')):
            with self.assertRaises(ValueError): prepare_upload_metadata(**dict(args, **changes))



class StartRequestTests(unittest.TestCase):
    def test_exact_reviewed_request(self):
        from urllib.parse import urlsplit, parse_qs
        from youtube_resume import prepare_upload_metadata, prepare_resumable_start_request
        args = dict(title='Test', description='Original café example', category_id='27',
                    privacy='private', made_for_kids=False, realistic_synthetic_media=False,
                    paid_placement=False, notify_subscribers=False)
        raw, query, digest = prepare_upload_metadata(**args)
        method, path, headers, body = prepare_resumable_start_request(
            reviewed_metadata_sha256=digest, total=1234, **args)
        self.assertEqual(method, 'POST')
        self.assertEqual(urlsplit(path).path, '/upload/youtube/v3/videos')
        self.assertEqual(parse_qs(urlsplit(path).query),
            {k: [v] for k, v in dict(query, uploadType='resumable').items()})
        self.assertEqual(body, raw)
        self.assertEqual(headers, {'Content-Type': 'application/json; charset=UTF-8',
            'Content-Length': str(len(raw)), 'X-Upload-Content-Length': '1234',
            'X-Upload-Content-Type': 'video/mp4'})
        for key, value in (('title','Changed'), ('privacy','public'),
            ('notify_subscribers',True), ('paid_placement',True),
            ('made_for_kids',True), ('realistic_synthetic_media',True)):
            with self.assertRaises(ValueError):
                prepare_resumable_start_request(reviewed_metadata_sha256=digest,
                    total=1234, **dict(args, **{key:value}))
        _, _, maximum_headers, _ = prepare_resumable_start_request(
            reviewed_metadata_sha256=digest, total=256 * 1024**3, **args)
        self.assertEqual(maximum_headers['X-Upload-Content-Length'], str(256 * 1024**3))
        for length in (0,-1,True,1.2,256 * 1024**3 + 1,2**63):
            with self.assertRaises(ValueError):
                prepare_resumable_start_request(reviewed_metadata_sha256=digest,
                    total=length, **args)
        for bad in ('b'*64, 'a'*63, None):
            with self.assertRaises(ValueError):
                prepare_resumable_start_request(reviewed_metadata_sha256=bad,
                    total=1234, **args)


class StartIntentTests(unittest.TestCase):
    def test_persistent_duplicate_and_attempt_collision(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from youtube_resume import reserve_upload_start
        args = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                    metadata_sha256='b'*64, total=1234, attempt_id='attempt-1')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'private.sqlite'
            with sqlite3.connect(path) as conn:
                self.assertTrue(reserve_upload_start(conn, **args))
            with sqlite3.connect(path) as other:
                for changes in ({}, {'attempt_id':'attempt-2'}, {'metadata_sha256':'c'*64},
                                {'total':1235}, {'media_sha256':'d'*64}):
                    self.assertFalse(reserve_upload_start(other, **dict(args, **changes)))
                self.assertEqual(other.execute('SELECT count(*) FROM youtube_upload_start_intents').fetchone()[0], 1)
                self.assertTrue(reserve_upload_start(other, **dict(args, media_sha256='d'*64, attempt_id='attempt-3')))

    def test_existing_binding_or_receipt_and_uncommitted(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from youtube_resume import reserve_upload_start
        args = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                    metadata_sha256='b'*64, total=1234, attempt_id='attempt-1')
        for table in ('youtube_upload_bindings', 'youtube_upload_receipts'):
            with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(Path(tmp)/'private.sqlite') as conn:
                conn.execute(f'CREATE TABLE {table}(channel TEXT, media_sha256 TEXT)')
                conn.execute(f'INSERT INTO {table} VALUES (?,?)', (args['channel'], args['media_sha256']))
                self.assertFalse(reserve_upload_start(conn, **args))
                self.assertTrue(conn.in_transaction)
                conn.commit()
                self.assertFalse(reserve_upload_start(conn, **args))
        with sqlite3.connect(':memory:') as conn:
            self.assertFalse(reserve_upload_start(conn, **args))
            with self.assertRaises(ValueError): reserve_upload_start(conn, **dict(args,total=True))


class ReservedStartResponseTests(unittest.TestCase):
    def test_exact_start_binding_and_conflicts(self):
        import sqlite3
        import tempfile
        import hashlib
        from pathlib import Path
        from youtube_resume import reserve_upload_start, bind_reserved_start_response
        intent = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                      metadata_sha256='b'*64, total=1234, attempt_id='attempt-1')
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=test_secret'
        args = dict(intent, observed_channel=intent['channel'], status=200, locations=[url])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'private.sqlite'
            with sqlite3.connect(path) as conn:
                self.assertFalse(bind_reserved_start_response(conn, **args))
                self.assertTrue(reserve_upload_start(conn, **intent))
                for changes in ({'status':201}, {'status':307}, {'status':429},
                                {'locations':[]}, {'locations':[url,url]},
                                {'locations':['https://evil.example/upload']},
                                {'attempt_id':'wrong'}, {'total':1235},
                                {'observed_channel':'UC'+'z'*22},
                                {'metadata_sha256':'c'*64}):
                    self.assertFalse(bind_reserved_start_response(conn, **dict(args, **changes)))
                self.assertTrue(bind_reserved_start_response(conn, **args))
                self.assertTrue(bind_reserved_start_response(conn, **args))
                self.assertFalse(bind_reserved_start_response(conn, **dict(args, locations=[url+'2'])))
                self.assertFalse(reserve_upload_start(conn, **intent))
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute('SELECT session_sha256 FROM youtube_upload_bindings').fetchone()[0],
                                 hashlib.sha256(url.encode('ascii')).hexdigest())
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_upload_start_intents').fetchone()[0],1)
                self.assertFalse(any('test_secret' in line for line in conn.iterdump()))
                conn.execute('CREATE TABLE youtube_upload_receipts(channel TEXT, media_sha256 TEXT)')
                conn.execute('INSERT INTO youtube_upload_receipts VALUES (?,?)',(intent['channel'],intent['media_sha256']))
                conn.commit()
                self.assertFalse(bind_reserved_start_response(conn, **args))



class PrivateSessionRetentionTests(unittest.TestCase):
    def test_private_round_trip_no_overwrite_and_tamper(self):
        import hashlib
        import os
        import tempfile
        from pathlib import Path
        from youtube_resume import retain_private_session, load_private_session
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=synthetic_test'
        with tempfile.TemporaryDirectory() as tmp:
            digest = retain_private_session(tmp, url)
            self.assertEqual(digest, hashlib.sha256(url.encode('ascii')).hexdigest())
            path = Path(tmp)/digest
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(load_private_session(tmp, digest), url)
            with self.assertRaisesRegex(ValueError, 'requires reconciliation'):
                retain_private_session(tmp, url)
            self.assertEqual(load_private_session(tmp, digest), url)
            os.chmod(path, 0o644)
            with self.assertRaisesRegex(ValueError, 'requires reconciliation'):
                load_private_session(tmp, digest)
            os.chmod(path, 0o600)
            path.write_text(url+'2')
            with self.assertRaisesRegex(ValueError, 'requires reconciliation'):
                load_private_session(tmp, digest)

    def test_links_permissions_and_missing_fail_closed(self):
        import hashlib
        import os
        import tempfile
        from pathlib import Path
        from youtube_resume import retain_private_session, load_private_session
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=synthetic_test'
        digest = hashlib.sha256(url.encode('ascii')).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root/'private'
            private.mkdir(mode=0o700)
            alias = root/'alias'
            alias.symlink_to(private, target_is_directory=True)
            with self.assertRaises(ValueError): retain_private_session(alias, url)
            with self.assertRaises(ValueError): load_private_session(private, digest)
            os.chmod(private, 0o755)
            with self.assertRaises(ValueError): retain_private_session(private, url)
            os.chmod(private, 0o700)
            target = root/'target'
            target.write_text(url)
            target.chmod(0o600)
            path = private/digest
            path.symlink_to(target)
            with self.assertRaises(ValueError): retain_private_session(private, url)
            with self.assertRaises(ValueError): load_private_session(private, digest)
            path.unlink()
            os.link(target, path)
            with self.assertRaises(ValueError): load_private_session(private, digest)
            with self.assertRaises(ValueError): load_private_session(private, '../target')
            self.assertEqual(target.read_text(), url)



class IntegratedPrivateBindingTests(unittest.TestCase):
    def test_binding_commits_only_after_private_retention(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from youtube_resume import reserve_upload_start, bind_reserved_start_response, load_private_session
        intent = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                      metadata_sha256='b'*64, total=1234, attempt_id='integrated-1')
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=synthetic_integrated'
        args = dict(intent, observed_channel=intent['channel'], status=200, locations=[url])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root/'sessions'
            private.mkdir(mode=0o700)
            with sqlite3.connect(root/'ledger.sqlite') as conn:
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=private))
                self.assertTrue(reserve_upload_start(conn, **intent))
                self.assertFalse(bind_reserved_start_response(conn, **dict(args, attempt_id='wrong'), private_directory=private))
                self.assertEqual(list(private.iterdir()), [])
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=root/'missing'))
                self.assertTrue(bind_reserved_start_response(conn, **args, private_directory=private))
                digest = hashlib.sha256(url.encode('ascii')).hexdigest()
                self.assertEqual(load_private_session(private, digest), url)
                self.assertEqual(conn.execute('SELECT session_sha256 FROM youtube_upload_bindings').fetchone()[0], digest)
                self.assertFalse(bind_reserved_start_response(conn, **dict(args, locations=[url+'2']), private_directory=private))
                self.assertEqual(len(list(private.iterdir())), 1)
                self.assertFalse(reserve_upload_start(conn, **intent))
                self.assertFalse(any('synthetic_integrated' in line for line in conn.iterdump()))


class RetainedStartRecoveryTests(unittest.TestCase):
    def test_orphan_retention_requires_explicit_exact_recovery(self):
        import sqlite3, tempfile
        from pathlib import Path
        from youtube_resume import reserve_upload_start, bind_reserved_start_response, retain_private_session
        intent = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                      metadata_sha256='b'*64, total=1234, attempt_id='recovery-1')
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=synthetic_recovery'
        args = dict(intent, observed_channel=intent['channel'], status=200, locations=[url])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root/'sessions'
            private.mkdir(mode=0o700)
            path = root/'ledger.sqlite'
            with sqlite3.connect(path) as conn:
                self.assertTrue(reserve_upload_start(conn, **intent))
                digest = retain_private_session(private, url)
            with sqlite3.connect(path) as conn:
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=private))
                self.assertFalse(bind_reserved_start_response(conn, **args, recovery_session_sha256=digest))
                for changes in ({'attempt_id':'wrong'}, {'total':1235}, {'status':201},
                                {'observed_channel':'UC'+'z'*22}, {'locations':[url+'2']}):
                    self.assertFalse(bind_reserved_start_response(conn, **dict(args, **changes),
                        private_directory=private, recovery_session_sha256=digest))
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=private,
                    recovery_session_sha256='c'*64))
                self.assertTrue(bind_reserved_start_response(conn, **args, private_directory=private,
                    recovery_session_sha256=digest))
                self.assertEqual(conn.execute('SELECT session_sha256 FROM youtube_upload_bindings').fetchone()[0], digest)
                self.assertFalse(reserve_upload_start(conn, **intent))
                self.assertEqual(len(list(private.iterdir())),1)
                self.assertFalse(any('synthetic_recovery' in line for line in conn.iterdump()))

    def test_recovery_never_creates_missing_or_accepts_corrupt_file(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from youtube_resume import reserve_upload_start, bind_reserved_start_response, retain_private_session
        intent = dict(channel='UC'+'a'*22, media_sha256='a'*64,
                      metadata_sha256='b'*64, total=1234, attempt_id='recovery-2')
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=synthetic_missing'
        digest = hashlib.sha256(url.encode('ascii')).hexdigest()
        args = dict(intent, observed_channel=intent['channel'], status=200, locations=[url])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root/'sessions'
            private.mkdir(mode=0o700)
            with sqlite3.connect(root/'ledger.sqlite') as conn:
                self.assertTrue(reserve_upload_start(conn, **intent))
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=private,
                    recovery_session_sha256=digest))
                self.assertEqual(list(private.iterdir()),[])
                retain_private_session(private,url)
                (private/digest).write_text(url+'changed')
                self.assertFalse(bind_reserved_start_response(conn, **args, private_directory=private,
                    recovery_session_sha256=digest))
                self.assertFalse(reserve_upload_start(conn, **intent))
                self.assertEqual((private/digest).read_text(),url+'changed')


class GuardedStartTests(unittest.TestCase):
    def test_quota_ownership_and_durable_intent(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import prepare_upload_metadata, prepare_guarded_upload_start
        metadata = dict(title='Test', description='Original example', category_id='27',
                        privacy='private', made_for_kids=False, realistic_synthetic_media=False,
                        paid_placement=False, notify_subscribers=False)
        _, _, digest = prepare_upload_metadata(**metadata)
        args = dict(metadata, project_id='project-a', attempt_id='start-a',
                    general_limit=4, upload_limit=3, access_token='synthetic-token',
                    expected_channel='UC'+'a'*22, media_sha256='a'*64,
                    reviewed_metadata_sha256=digest, total=1234)
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(Path(tmp)/'private.sqlite') as conn:
            media = Path(tmp)/'reviewed.mp4'
            media.write_bytes(b'x'*1234)
            args.update(media_path=media, media_sha256=hashlib.sha256(media.read_bytes()).hexdigest())
            other = Path(tmp)/'other.mp4'
            other.write_bytes(b'y'*1234)
            other_hash = hashlib.sha256(other.read_bytes()).hexdigest()
            with patch('youtube_resume._read_youtube_resource', return_value={'items': [{'id': args['expected_channel']}], 'pageInfo': {'totalResults': 1}}) as own:
                with self.assertRaises(ValueError):
                    prepare_guarded_upload_start(conn, **dict(args, title='Changed'))
                own.assert_not_called()
                for changes in ({'media_sha256':'c'*64}, {'total':1233},
                                {'media_path':Path(tmp)/'missing'}):
                    with self.assertRaises(ValueError):
                        prepare_guarded_upload_start(conn, **dict(args, **changes))
                link = Path(tmp)/'linked.mp4'
                link.symlink_to(media)
                with self.assertRaises(ValueError):
                    prepare_guarded_upload_start(conn, **dict(args, media_path=link))
                own.assert_not_called()
                self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='youtube_quota_attempts'").fetchone())
                self.assertIsNone(prepare_guarded_upload_start(conn, **dict(args, upload_limit=0, project_id='empty')))
                own.assert_not_called()
                result = prepare_guarded_upload_start(conn, **args)
                self.assertIsNotNone(result)
                day, request = result
                self.assertEqual(request[0], 'POST')
                own.assert_called_once_with(access_token='synthetic-token', path='/youtube/v3/channels?part=id&mine=true')
                self.assertEqual(conn.execute('SELECT general_units,upload_units FROM youtube_quota_attempts WHERE project_id=?', ('project-a',)).fetchone(), (1,1))
                self.assertEqual(conn.execute('SELECT attempt_id FROM youtube_upload_start_intents').fetchone(), ('start-a',))
                self.assertIsNone(prepare_guarded_upload_start(conn, **args))
                self.assertEqual(own.call_count, 1)
                self.assertIsNone(prepare_guarded_upload_start(conn, **dict(args, attempt_id='start-b')))
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_upload_start_intents').fetchone()[0],1)
                self.assertFalse(any('synthetic-token' in line for line in conn.iterdump()))
            with patch('youtube_resume._read_youtube_resource', return_value={'items': [{'id': 'UC'+'z'*22}]}):
                self.assertIsNone(prepare_guarded_upload_start(conn, **dict(args, attempt_id='start-c',media_sha256=other_hash,media_path=other)))
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_upload_start_intents').fetchone()[0],1)
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_quota_attempts WHERE project_id=?', ('project-a',)).fetchone()[0],3)
            with patch('youtube_resume.check_authenticated_channel') as own:
                self.assertIsNone(prepare_guarded_upload_start(conn, **dict(args, attempt_id='start-d',media_sha256=other_hash,media_path=other)))
                own.assert_not_called()

    def test_ephemeral_and_midnight_fail_closed(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import prepare_upload_metadata, prepare_guarded_upload_start
        metadata = dict(title='Test', description='', category_id='27', privacy='private',
                        made_for_kids=False, realistic_synthetic_media=False,
                        paid_placement=False, notify_subscribers=False)
        _, _, digest = prepare_upload_metadata(**metadata)
        args = dict(metadata, project_id='project-b', attempt_id='start-a',
                    general_limit=2, upload_limit=2, access_token='synthetic-token',
                    expected_channel='UC'+'a'*22, media_sha256='a'*64,
                    reviewed_metadata_sha256=digest,total=1)
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(Path(tmp)/'db.sqlite') as conn:
            media = Path(tmp)/'reviewed.mp4'
            media.write_bytes(b'x')
            args.update(media_path=media, media_sha256=hashlib.sha256(b'x').hexdigest())
            with sqlite3.connect(':memory:') as ephemeral, patch('youtube_resume.check_authenticated_channel') as own:
                self.assertIsNone(prepare_guarded_upload_start(ephemeral, **args))
                own.assert_not_called()
            with patch('youtube_resume._pacific_quota_day', side_effect=['2026-12-16','2026-12-17','2026-12-17','2026-12-17','2026-12-17']), patch('youtube_resume.check_authenticated_channel') as own:
                self.assertIsNone(prepare_guarded_upload_start(conn, **args))
                own.assert_not_called()
                self.assertEqual(conn.execute('SELECT count(*) FROM youtube_quota_attempts').fetchone()[0],1)


class ReviewedChunkTests(unittest.TestCase):
    def test_chunk_bytes_and_headers_bound_to_complete_reviewed_hash(self):
        import hashlib, tempfile
        from pathlib import Path
        from youtube_resume import prepare_reviewed_upload_chunk
        raw = bytes(range(256)) * 5000 + b'end'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'reviewed.mp4'
            p.write_bytes(raw)
            args = dict(media_sha256=hashlib.sha256(raw).hexdigest(), total=len(raw),
                        chunk_size=256*1024)
            for start in (0, 1000001, 1048500, len(raw)-3):
                headers, body = prepare_reviewed_upload_chunk(p, **args,
                    decision=UploadDecision('resume',start))
                expected = raw[start:start+args['chunk_size']]
                self.assertEqual(body,expected)
                self.assertEqual(headers['Content-Length'],str(len(expected)))
                self.assertEqual(headers['Content-Range'],f'bytes {start}-{start+len(expected)-1}/{len(raw)}')
            p.write_bytes(b'z'+raw[1:])
            with self.assertRaises(ValueError):
                prepare_reviewed_upload_chunk(p, **args,decision=UploadDecision('resume',len(raw)-3))
            self.assertEqual(body,b'end')

    def test_bad_offsets_and_sizes_fail_closed(self):
        from youtube_resume import prepare_reviewed_upload_chunk
        for decision in (UploadDecision('reconcile'), UploadDecision('resume',True),
                         UploadDecision('resume',-1), UploadDecision('resume',10),
                         UploadDecision('resume',0,'abcDEF_123-')):
            with self.assertRaises(ValueError):
                prepare_reviewed_upload_chunk('missing',media_sha256='a'*64,total=10,decision=decision)
        for size in (0,1,True,256*1024+1,5*1024*1024):
            with self.assertRaises(ValueError):
                prepare_reviewed_upload_chunk('missing',media_sha256='a'*64,total=10,
                    decision=UploadDecision('resume',0),chunk_size=size)

class ReservedReceiptTests(unittest.TestCase):
    def test_receipt_reads_reserve_two_units_and_refuse_replay(self):
        import sqlite3
        import tempfile
        from contextlib import closing
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import (reconcile_reserved_recorded_upload,
                                    bind_upload_session, record_upload_receipt)
        channel, media, metadata = 'UC'+'a'*22, 'a'*64, 'b'*64
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        with tempfile.TemporaryDirectory() as directory, closing(sqlite3.connect(Path(directory)/'quota.sqlite')) as db:
            bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                                media_sha256=media, metadata_sha256=metadata, total=100,
                                session_url=session)
            record_upload_receipt(db, channel=channel, media_sha256=media,
                                  metadata_sha256=metadata, session_url=session,
                                  video_id='abcDEF_123-', observed_channel=channel)
            db.commit()
            args = dict(project_id='project-a', general_limit=4, upload_limit=0,
                        access_token='fictional-token', expected_channel=channel,
                        media_sha256=media, metadata_sha256=metadata)
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-16') as day, \
                 patch('youtube_resume.check_authenticated_channel', return_value='matched_expected_channel') as owner, \
                 patch('youtube_resume.check_authenticated_video', return_value='processed_nonpublic') as video:
                self.assertEqual(reconcile_reserved_recorded_upload(db, attempt_id='first', **args), 'processed_nonpublic')
                self.assertEqual(reconcile_reserved_recorded_upload(db, attempt_id='first', **args), 'reconcile')
                owner.assert_called_once()
                video.assert_called_once()
                # Rollover between ownership and video GET prevents the second read.
                def rollover(**kwargs):
                    day.return_value = '2026-12-17'
                    return 'matched_expected_channel'
                owner.side_effect = rollover
                self.assertEqual(reconcile_reserved_recorded_upload(db, attempt_id='second', **args), 'reconcile')
                video.assert_called_once()
                day.return_value = '2026-12-16'
                self.assertEqual(reconcile_reserved_recorded_upload(db, attempt_id='third', **args), 'reconcile')
                self.assertEqual(owner.call_count, 2)
                self.assertEqual(db.execute('SELECT sum(general_units),sum(upload_units) FROM youtube_quota_attempts').fetchone(), (4,0))

class ContradictoryProbeCompletionTests(unittest.TestCase):
    def test_completion_with_range_or_location_requires_reconciliation(self):
        from unittest.mock import MagicMock, patch
        from youtube_resume import _send_status_probe
        request = ('PUT', '/upload/youtube/v3/videos?upload_id=fictional',
                   {'Content-Length': '0', 'Content-Range': 'bytes */10'}, b'')
        for status in (200, 201):
            for headers in ([('Location', 'https://example.invalid/replacement')],
                            [('rAnGe', 'bytes=0-4')], []):
                with self.subTest(status=status, headers=headers):
                    response = MagicMock()
                    response.status = status
                    response.getheaders.return_value = headers
                    response.read.return_value = b'{"id":"abcDEF_123-"}'
                    with patch('http.client.HTTPSConnection') as transport:
                        transport.return_value.getresponse.return_value = response
                        result = _send_status_probe('fictional-token', 10, request)
                    if headers:
                        self.assertEqual(result.action, 'reconcile')
                        response.read.assert_not_called()
                    else:
                        self.assertEqual(result.action, 'verify_channel_and_processing')
                    transport.return_value.close.assert_called_once()

class RetryAfterProbeTests(unittest.TestCase):
    def test_provider_delay_prevents_immediate_resume(self):
        from unittest.mock import MagicMock, patch
        from youtube_resume import _send_status_probe
        request = ('PUT', '/upload/youtube/v3/videos?upload_id=fictional',
                   {'Content-Length':'0','Content-Range':'bytes */10'}, b'')
        for status in (308, 429, 503):
            for values, action, delay in (
                (['120'], 'backoff_then_probe', 120),
                (['0'], 'backoff_then_probe', 0),
                (['garbage'], 'reconcile', None),
                (['10','20'], 'reconcile', None),
                ([], 'resume' if status == 308 else 'backoff_then_probe', None)):
                with self.subTest(status=status, values=values):
                    response = MagicMock()
                    response.status = status
                    response.getheaders.return_value = ([('Range','bytes=0-4')] if status == 308 else []) + [('rEtRy-AfTeR',v) for v in values]
                    with patch('http.client.HTTPSConnection') as transport:
                        transport.return_value.getresponse.return_value = response
                        result = _send_status_probe('fictional-token',10,request)
                    self.assertEqual(result.action,action)
                    self.assertEqual(result.retry_after_seconds,delay)
                    self.assertEqual(result.offset,5 if action == 'resume' else None)
                    transport.return_value.request.assert_called_once()
                    transport.return_value.close.assert_called_once()

    def test_http_date_delay(self):
        from datetime import datetime, timezone
        from youtube_resume import _retry_after_seconds
        now = datetime(2026,12,16,23,0,0,500000,tzinfo=timezone.utc)
        self.assertEqual(_retry_after_seconds(['Wed, 16 Dec 2026 23:01:00 GMT'],now=now),60)
        self.assertEqual(_retry_after_seconds(['Wed, 16 Dec 2026 22:59:00 GMT'],now=now),0)
        with self.assertRaises(ValueError):
            _retry_after_seconds(['Wed, 16 Dec 2026 23:01:00'],now=now)


class PersistentProbeCooldownTests(unittest.TestCase):
    def test_delay_survives_reopen_and_does_not_burn_quota(self):
        import sqlite3, tempfile
        from contextlib import closing
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import bind_upload_session, execute_reserved_status_probe
        channel, media, metadata = 'UC'+'a'*22, 'a'*64, 'b'*64
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        args = dict(project_id='project-a', general_units=1, upload_units=1,
                    general_limit=10, upload_limit=10, access_token='fictional-token',
                    expected_channel=channel, media_sha256=media, metadata_sha256=metadata,
                    total=100, session_url=session)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'private.sqlite'
            with patch('youtube_resume._pacific_quota_day', return_value='2026-12-16'), \
                 patch('time.time', return_value=1000.25) as clock, \
                 patch('youtube_resume.execute_status_probe',
                       return_value=UploadDecision('backoff_then_probe', retry_after_seconds=120)) as probe:
                with closing(sqlite3.connect(path)) as db:
                    bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                                        media_sha256=media, metadata_sha256=metadata,
                                        total=100, session_url=session)
                    db.commit()
                    self.assertEqual(execute_reserved_status_probe(db, attempt_id='first', **args).action,
                                     'backoff_then_probe')
                    self.assertEqual(db.execute('SELECT not_before FROM youtube_probe_cooldowns').fetchone(), (1121,))
                with closing(sqlite3.connect(path)) as db:
                    clock.return_value = 1100.1
                    result = execute_reserved_status_probe(db, attempt_id='second', **args)
                    self.assertEqual(result, UploadDecision('backoff_then_probe', retry_after_seconds=21))
                    self.assertEqual(probe.call_count, 1)
                    self.assertEqual(db.execute('SELECT count(*) FROM youtube_quota_attempts').fetchone(), (1,))
                    clock.return_value = 1121
                    probe.return_value = UploadDecision('resume', 10)
                    self.assertEqual(execute_reserved_status_probe(db, attempt_id='second', **args),
                                     UploadDecision('resume', 10))
                    self.assertEqual(probe.call_count, 2)
                    self.assertEqual(db.execute('SELECT count(*) FROM youtube_quota_attempts').fetchone(), (2,))
                    self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone(), (0,))




class GuardedStartTransportTests(unittest.TestCase):
    def test_single_post_binding_and_uncertain_outcomes(self):
        import hashlib
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import execute_guarded_upload_start, prepare_upload_metadata
        channel = 'UC' + 'a' * 22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        metadata = dict(title='Original test', description='Fictional data',
                        category_id='27', privacy='private', made_for_kids=False,
                        realistic_synthetic_media=False, paid_placement=False,
                        notify_subscribers=False)
        _, _, digest = prepare_upload_metadata(**metadata)
        for status, headers, error, expected in (
                (200, [('Location', url)], None, 'session_bound'),
                (200, [('Location', url), ('location', url)], None, 'reconcile_start'),
                (200, [('Location', url), ('Range','bytes=0-2')], None, 'reconcile_start'),
                (200, [('Location', 'https://example.invalid/secret')], None, 'reconcile_start'),
                (307, [('Location', url)], None, 'reconcile_start'),
                (503, [], None, 'reconcile_start'),
                (200, [], OSError('fictional secret'), 'reconcile_start')):
            with self.subTest(status=status, headers=headers, error=type(error).__name__):
                with tempfile.TemporaryDirectory() as folder:
                    directory = Path(folder)
                    private = directory / 'sessions'
                    private.mkdir(mode=0o700)
                    media = directory / 'media.mp4'
                    media.write_bytes(b'fictional media')
                    db = sqlite3.connect(directory / 'private.sqlite')
                    args = dict(project_id='project-a', general_limit=10, upload_limit=10,
                                access_token='fictional-token', expected_channel=channel,
                                media_sha256=hashlib.sha256(media.read_bytes()).hexdigest(),
                                reviewed_metadata_sha256=digest, total=media.stat().st_size,
                                media_path=media, private_directory=private, **metadata)
                    try:
                        with patch('youtube_resume._pacific_quota_day', return_value='2026-12-19'), \
                             patch('youtube_resume.check_authenticated_channel', return_value='matched_expected_channel'), \
                             patch('http.client.HTTPSConnection') as transport:
                            connection = transport.return_value
                            response = connection.getresponse.return_value
                            response.status = status
                            response.getheaders.return_value = headers
                            connection.request.side_effect = error
                            self.assertEqual(execute_guarded_upload_start(db, attempt_id='first', **args), expected)
                            self.assertEqual(db.execute('SELECT count(*) FROM youtube_upload_start_intents').fetchone()[0], 1)
                            self.assertEqual(execute_guarded_upload_start(db, attempt_id='second', **args),
                                             'blocked_or_reconcile')
                            connection.request.assert_called_once()
                            connection.close.assert_called_once()
                            transport.assert_called_once_with('www.googleapis.com', timeout=10)
                            self.assertEqual(connection.request.call_args.args[0], 'POST')
                            self.assertEqual(connection.request.call_args.kwargs['headers']['Authorization'],
                                             'Bearer fictional-token')
                            response.read.assert_not_called()
                            if expected == 'session_bound':
                                self.assertEqual(db.execute('SELECT count(*) FROM youtube_upload_bindings').fetchone()[0], 1)
                                self.assertEqual(len(list(private.iterdir())), 1)
                            else:
                                self.assertEqual(len(list(private.iterdir())), 0)
                    finally:
                        db.close()


class GuardedChunkTransportTests(unittest.TestCase):
    def test_fresh_probe_and_single_chunk_or_no_write(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, retain_private_session,
                                    execute_reserved_upload_chunk)
        channel = 'UC' + 'a'*22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        original = b'a' * (256*1024) + b'final'
        for probe, chunk_result, changed, expected, sends in (
                (UploadDecision('resume',0), UploadDecision('resume',256*1024), False, 'probe_required',1),
                (UploadDecision('resume',0), UploadDecision('resume',len(original)), False, 'reconcile',1),
                (UploadDecision('resume',256*1024), UploadDecision('verify_channel_and_processing',video_id='abcDEF_123-'), False, 'verify_channel_and_processing',1),
                (UploadDecision('resume',0), UploadDecision('verify_channel_and_processing',video_id='abcDEF_123-'), False, 'reconcile',1),
                (UploadDecision('resume',0), UploadDecision('backoff_then_probe',retry_after_seconds=120), False, 'backoff_then_probe',1),
                (UploadDecision('resume',0), UploadDecision('reconcile'), False, 'reconcile',1),
                (UploadDecision('resume',0), UploadDecision('resume',0), False, 'backoff_then_probe',1),
                (UploadDecision('resume',0), UploadDecision('reconcile'), True, 'reconcile',0),
                (UploadDecision('backoff_then_probe',retry_after_seconds=90), None, False, 'backoff_then_probe',0),
                (UploadDecision('verify_channel_and_processing',video_id='abcDEF_123-'), None, False, 'verify_channel_and_processing',0)):
            with self.subTest(probe=probe, chunk_result=chunk_result, changed=changed):
                with tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    private = root/'sessions'
                    private.mkdir(mode=0o700)
                    media = root/'media.mp4'
                    media.write_bytes(b'b'+original[1:] if changed else original)
                    digest = hashlib.sha256(original).hexdigest()
                    db = sqlite3.connect(root/'private.sqlite')
                    try:
                        session_digest = retain_private_session(private,url)
                        bind_upload_session(db,expected_channel=channel,observed_channel=channel,
                                            media_sha256=digest,metadata_sha256='b'*64,
                                            total=len(original),session_url=url)
                        db.commit()
                        args = dict(project_id='project-a',probe_general_units=1,probe_upload_units=1,
                                    chunk_general_units=0,chunk_upload_units=1,
                                    general_limit=10,upload_limit=10,access_token='fictional-token',
                                    expected_channel=channel,media_sha256=digest,metadata_sha256='b'*64,
                                    total=len(original),session_sha256=session_digest,
                                    private_directory=private,media_path=media,chunk_size=256*1024)
                        def send(*a):
                            self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone(),(1,))
                            return chunk_result
                        with patch('youtube_resume._pacific_quota_day',return_value='2026-12-19'), \
                             patch('youtube_resume.execute_status_probe',return_value=probe) as read, \
                             patch('youtube_resume._send_status_probe',side_effect=send) as write:
                            result=execute_reserved_upload_chunk(db,attempt_id='first',**args)
                            self.assertEqual(result.action,expected)
                            read.assert_called_once()
                            self.assertEqual(write.call_count,sends)
                            if sends:
                                _,_,request=write.call_args.args
                                start=probe.offset
                                payload=original[start:start+256*1024]
                                self.assertEqual(request[0],'PUT')
                                self.assertEqual(request[3],payload)
                                self.assertEqual(request[2]['Content-Range'],
                                                 f'bytes {start}-{start+len(payload)-1}/{len(original)}')
                            self.assertEqual(db.execute('SELECT general_units,upload_units FROM youtube_quota_attempts').fetchone(),(1,2))
                            self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone(),(0,))
                            execute_reserved_upload_chunk(db,attempt_id='first',**args)
                            read.assert_called_once()
                            self.assertEqual(write.call_count,sends)
                    finally:
                        db.close()



class UploadLifecycleRestartTests(unittest.TestCase):
    def test_start_restart_ambiguous_final_chunk_then_completed_probe(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from contextlib import closing
        from unittest.mock import patch
        from youtube_resume import (execute_guarded_upload_start, prepare_upload_metadata,
                                    execute_reserved_upload_chunk, record_upload_receipt)
        channel = 'UC' + 'a'*22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        video_id = 'abcDEF_123-'
        metadata = dict(title='Original test', description='Fictional data',
                        category_id='27', privacy='private', made_for_kids=False,
                        realistic_synthetic_media=False, paid_placement=False,
                        notify_subscribers=False)
        _, _, metadata_digest = prepare_upload_metadata(**metadata)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private = root/'sessions'
            private.mkdir(mode=0o700)
            media = root/'media.mp4'
            payload = b'fictional reviewed media'
            media.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            path = root/'private.sqlite'
            common = dict(project_id='project-a', general_limit=20, upload_limit=20,
                          access_token='fictional-token', expected_channel=channel,
                          media_sha256=digest, total=len(payload), media_path=media,
                          private_directory=private)
            with patch('youtube_resume._pacific_quota_day',return_value='2026-12-19'), \
                 patch('youtube_resume.check_authenticated_channel',return_value='matched_expected_channel'):
                with closing(sqlite3.connect(path)) as db, patch('http.client.HTTPSConnection') as post:
                    post.return_value.getresponse.return_value.status = 200
                    post.return_value.getresponse.return_value.getheaders.return_value = [('Location',url)]
                    self.assertEqual(execute_guarded_upload_start(db,attempt_id='start',
                        reviewed_metadata_sha256=metadata_digest,**common,**metadata),'session_bound')
                    post.return_value.request.assert_called_once()
                session_digest = hashlib.sha256(url.encode('ascii')).hexdigest()
                args = dict(**common,metadata_sha256=metadata_digest,session_sha256=session_digest,
                            probe_general_units=1,probe_upload_units=1,
                            chunk_general_units=0,chunk_upload_units=1,chunk_size=256*1024)
                with closing(sqlite3.connect(path)) as db, \
                     patch('youtube_resume.execute_status_probe',return_value=UploadDecision('resume',0)) as probe, \
                     patch('youtube_resume._send_status_probe',return_value=UploadDecision('reconcile')) as send:
                    self.assertEqual(execute_reserved_upload_chunk(db,attempt_id='ambiguous',**args).action,'reconcile')
                    probe.assert_called_once()
                    send.assert_called_once()
                    self.assertEqual(send.call_args.args[2][3],payload)
                with closing(sqlite3.connect(path)) as db, \
                     patch('youtube_resume.execute_status_probe',return_value=UploadDecision(
                         'verify_channel_and_processing',video_id=video_id)) as probe, \
                     patch('youtube_resume._send_status_probe') as send, \
                     patch('http.client.HTTPSConnection') as post:
                    self.assertEqual(execute_guarded_upload_start(db,attempt_id='repeat-start',
                        reviewed_metadata_sha256=metadata_digest,**common,**metadata),'blocked_or_reconcile')
                    post.assert_not_called()
                    self.assertEqual(execute_reserved_upload_chunk(db,attempt_id='recover',**args),
                        UploadDecision('verify_channel_and_processing',video_id=video_id))
                    probe.assert_called_once()
                    send.assert_not_called()
                    self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name='youtube_upload_receipts'").fetchone(),(0,))
                    # Simulate independently verified provider ownership before committing the receipt.
                    record_upload_receipt(db,channel=channel,observed_channel=channel,
                        media_sha256=digest,metadata_sha256=metadata_digest,
                        session_url=url,video_id=video_id)
                    db.commit()
                with closing(sqlite3.connect(path)) as db, \
                     patch('youtube_resume.execute_status_probe') as probe, \
                     patch('youtube_resume._send_status_probe') as send:
                    self.assertEqual(db.execute('SELECT video_id FROM youtube_upload_receipts').fetchone(),(video_id,))
                    self.assertEqual(execute_reserved_upload_chunk(db,attempt_id='after-receipt',**args).action,'reconcile')
                    probe.assert_not_called()
                    send.assert_not_called()



class UploadClaimContentionTests(unittest.TestCase):
    def test_concurrent_and_persisted_claim_blocks_second_worker_before_quota(self):
        import hashlib, sqlite3, tempfile
        from contextlib import closing
        from pathlib import Path
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, retain_private_session,
                                    execute_reserved_upload_chunk)
        channel = 'UC' + 'a' * 22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private = root / 'sessions'
            private.mkdir(mode=0o700)
            media = root / 'media.mp4'
            payload = b'fictional reviewed media'
            media.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            session_digest = retain_private_session(private, url)
            path = root / 'private.sqlite'
            args = dict(project_id='project-a', general_limit=10, upload_limit=10,
                        probe_general_units=1, probe_upload_units=1,
                        chunk_general_units=0, chunk_upload_units=1,
                        access_token='fictional-token', expected_channel=channel,
                        media_sha256=digest, metadata_sha256='b'*64,
                        total=len(payload), session_sha256=session_digest,
                        private_directory=private, media_path=media,
                        chunk_size=256*1024)
            with closing(sqlite3.connect(path)) as first, closing(sqlite3.connect(path)) as second:
                bind_upload_session(first, expected_channel=channel, observed_channel=channel,
                                    media_sha256=digest, metadata_sha256='b'*64,
                                    total=len(payload), session_url=url)
                first.commit()
                def contested_probe(*a, **kw):
                    self.assertEqual(second.execute(
                        'SELECT attempt_id FROM youtube_probe_claims').fetchone(), ('first',))
                    self.assertEqual(execute_reserved_upload_chunk(
                        second, attempt_id='second', **args).action, 'reconcile')
                    self.assertEqual(second.execute(
                        'SELECT count(*) FROM youtube_quota_attempts').fetchone(), (1,))
                    return UploadDecision('resume', 0)
                with patch('youtube_resume._pacific_quota_day', return_value='2026-12-19'), \
                     patch('youtube_resume.execute_status_probe', side_effect=contested_probe) as probe, \
                     patch('youtube_resume._send_status_probe', return_value=UploadDecision(
                         'verify_channel_and_processing', video_id='abcDEF_123-')) as send:
                    self.assertEqual(execute_reserved_upload_chunk(
                        first, attempt_id='first', **args).action,
                        'verify_channel_and_processing')
                    probe.assert_called_once()
                    send.assert_called_once()
                self.assertEqual(first.execute(
                    'SELECT count(*) FROM youtube_probe_claims').fetchone(), (0,))
                # Simulate an interrupted worker whose committed claim survived restart.
                first.execute('INSERT INTO youtube_probe_claims VALUES (?,?,?)',
                              (channel, digest, 'interrupted'))
                first.commit()
            with closing(sqlite3.connect(path)) as reopened, \
                 patch('youtube_resume.execute_status_probe') as probe, \
                 patch('youtube_resume._send_status_probe') as send:
                self.assertEqual(execute_reserved_upload_chunk(
                    reopened, attempt_id='after-restart', **args).action, 'reconcile')
                probe.assert_not_called()
                send.assert_not_called()
                self.assertEqual(reopened.execute(
                    'SELECT attempt_id FROM youtube_probe_claims').fetchone(), ('interrupted',))
                self.assertEqual(reopened.execute(
                    'SELECT count(*) FROM youtube_quota_attempts').fetchone(), (1,))


class CompletionReceiptOrchestrationTests(unittest.TestCase):
    def test_verified_completion_is_durable_and_uncertainty_does_not_record(self):
        import sqlite3, tempfile
        from pathlib import Path
        from contextlib import closing
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, retain_private_session,
                                    execute_reserved_completion_probe)
        channel = 'UC' + 'a'*22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        video_id = 'abcDEF_123-'
        for action, verification, expected in (
                ('verify_channel_and_processing', 'wait_processing', 'receipt_recorded'),
                ('verify_channel_and_processing', 'processed_nonpublic', 'receipt_recorded'),
                ('verify_channel_and_processing', 'reconcile', 'reconcile'),
                ('verify_channel_and_processing', 'blocked_provider_failure', 'reconcile'),
                ('resume', None, 'resume')):
            with self.subTest(action=action, verification=verification):
                with tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    private = root/'sessions'
                    private.mkdir(mode=0o700)
                    digest = retain_private_session(private, url)
                    path = root/'private.sqlite'
                    args = dict(project_id='project-a', general_limit=10, upload_limit=10,
                                probe_general_units=1, probe_upload_units=1,
                                access_token='fictional-token', expected_channel=channel,
                                media_sha256='a'*64, metadata_sha256='b'*64, total=100,
                                session_sha256=digest, private_directory=private)
                    with closing(sqlite3.connect(path)) as db:
                        bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                            media_sha256='a'*64, metadata_sha256='b'*64, total=100, session_url=url)
                        db.commit()
                        decision = (UploadDecision(action, video_id=video_id)
                                    if action != 'resume' else UploadDecision('resume', 5))
                        def verify(**kwargs):
                            self.assertEqual(db.execute('SELECT attempt_id FROM youtube_probe_claims').fetchone(), ('first',))
                            self.assertEqual(kwargs['expected_id'], video_id)
                            self.assertEqual(kwargs['expected_channel'], channel)
                            return verification
                        with patch('youtube_resume._pacific_quota_day', return_value='2026-12-20'), \
                             patch('youtube_resume.execute_status_probe', return_value=decision) as probe, \
                             patch('youtube_resume.check_authenticated_video', side_effect=verify) as video, \
                             patch('youtube_resume._send_fresh_reviewed_chunk') as send:
                            result = execute_reserved_completion_probe(db, attempt_id='first', **args)
                            self.assertEqual(result.action, expected)
                            probe.assert_called_once()
                            self.assertEqual(video.call_count, 0 if action == 'resume' else 1)
                            send.assert_not_called()
                            self.assertEqual(db.execute('SELECT general_units,upload_units FROM youtube_quota_attempts').fetchone(), (2,1))
                            self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone(), (0,))
                    with closing(sqlite3.connect(path)) as reopened:
                        if expected == 'receipt_recorded':
                            self.assertEqual(reopened.execute('SELECT video_id FROM youtube_upload_receipts').fetchone(), (video_id,))
                            with patch('youtube_resume.execute_status_probe') as probe:
                                self.assertEqual(execute_reserved_completion_probe(
                                    reopened, attempt_id='again', **args).action, 'reconcile')
                                probe.assert_not_called()
                        else:
                            self.assertEqual(reopened.execute(
                                "SELECT count(*) FROM sqlite_master WHERE name='youtube_upload_receipts'").fetchone(), (0,))


class CompletionReceiptRaceTests(unittest.TestCase):
    def test_changed_claim_binding_and_receipt_failure_are_fail_closed(self):
        import sqlite3, tempfile
        from pathlib import Path
        from contextlib import closing
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, retain_private_session,
                                    execute_reserved_completion_probe, record_upload_receipt)
        channel = 'UC' + 'a'*22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        video_id = 'abcDEF_123-'
        for failure in ('claim_replaced', 'binding_changed', 'receipt_write_failed'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                private = root/'sessions'
                private.mkdir(mode=0o700)
                digest = retain_private_session(private, url)
                path = root/'private.sqlite'
                args = dict(project_id='project-a', general_limit=10, upload_limit=10,
                            probe_general_units=1, probe_upload_units=1,
                            access_token='fictional-token', expected_channel=channel,
                            media_sha256='a'*64, metadata_sha256='b'*64, total=100,
                            session_sha256=digest, private_directory=private)
                with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(path)) as other:
                    bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                        media_sha256='a'*64, metadata_sha256='b'*64, total=100, session_url=url)
                    db.commit()

                    def verify(**kwargs):
                        if failure == 'claim_replaced':
                            other.execute("UPDATE youtube_probe_claims SET attempt_id='replacement'")
                        elif failure == 'binding_changed':
                            other.execute("UPDATE youtube_upload_bindings SET metadata_sha256=?", ('c'*64,))
                        other.commit()
                        return 'processed_nonpublic'

                    def receipt(conn, **kwargs):
                        if failure != 'receipt_write_failed':
                            self.fail('stale claim or binding reached receipt writer')
                        record_upload_receipt(conn, **kwargs)
                        raise sqlite3.OperationalError('injected failure after insert')

                    with patch('youtube_resume._pacific_quota_day', return_value='2026-12-20'), \
                         patch('youtube_resume.execute_status_probe', return_value=UploadDecision(
                             'verify_channel_and_processing', video_id=video_id)), \
                         patch('youtube_resume.check_authenticated_video', side_effect=verify), \
                         patch('youtube_resume.record_upload_receipt', side_effect=receipt) as writer, \
                         patch('youtube_resume._send_fresh_reviewed_chunk') as send:
                        result = execute_reserved_completion_probe(db, attempt_id='first', **args)
                        self.assertEqual(result.action, 'reconcile')
                        self.assertEqual(writer.call_count, int(failure == 'receipt_write_failed'))
                        send.assert_not_called()
                    exists = db.execute("SELECT count(*) FROM sqlite_master WHERE name='youtube_upload_receipts'").fetchone()[0]
                    if exists:
                        self.assertEqual(db.execute('SELECT count(*) FROM youtube_upload_receipts').fetchone(), (0,))
                    self.assertEqual(db.execute('SELECT general_units,upload_units FROM youtube_quota_attempts').fetchone(), (2,1))
                    claims = db.execute('SELECT attempt_id FROM youtube_probe_claims').fetchall()
                    self.assertEqual(claims, [('replacement',)] if failure == 'claim_replaced' else [])


class ChunkCompletionOptInTests(unittest.TestCase):
    def test_completion_uses_same_claim_and_extra_quota_only_when_opted_in(self):
        import hashlib, sqlite3, tempfile
        from pathlib import Path
        from contextlib import closing
        from unittest.mock import patch
        from youtube_resume import (bind_upload_session, retain_private_session,
                                    execute_reserved_upload_chunk)
        channel = 'UC' + 'a'*22
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        video_id = 'abcDEF_123-'
        complete = UploadDecision('verify_channel_and_processing', video_id=video_id)
        for opt_in, initial_complete, verified, general_limit, expected in (
                (True, False, 'processed_nonpublic', 10, 'receipt_recorded'),
                (True, True, 'wait_processing', 10, 'receipt_recorded'),
                (True, False, 'reconcile', 10, 'reconcile'),
                (False, False, None, 10, 'verify_channel_and_processing'),
                (True, False, None, 1, 'reconcile')):
            with self.subTest(opt_in=opt_in, initial_complete=initial_complete,
                              verified=verified, limit=general_limit), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                private = root/'sessions'
                private.mkdir(mode=0o700)
                session_digest = retain_private_session(private, url)
                media = root/'video.mp4'
                media.write_bytes(b'fictional media')
                digest = hashlib.sha256(media.read_bytes()).hexdigest()
                total = media.stat().st_size
                args = dict(project_id='project-a', attempt_id='first',
                            general_limit=general_limit, upload_limit=10,
                            probe_general_units=1, probe_upload_units=1,
                            chunk_general_units=0, chunk_upload_units=1,
                            access_token='fictional-token', expected_channel=channel,
                            media_sha256=digest, metadata_sha256='b'*64, total=total,
                            session_sha256=session_digest, private_directory=private,
                            media_path=media, verify_completion=opt_in)
                with closing(sqlite3.connect(root/'private.sqlite')) as db:
                    bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                        media_sha256=digest, metadata_sha256='b'*64, total=total, session_url=url)
                    db.commit()
                    def verify(**kwargs):
                        self.assertEqual(db.execute('SELECT attempt_id FROM youtube_probe_claims').fetchone(), ('first',))
                        self.assertEqual(kwargs['expected_id'], video_id)
                        return verified
                    with patch('youtube_resume._pacific_quota_day', return_value='2026-12-20'), \
                         patch('youtube_resume.execute_status_probe', return_value=complete if initial_complete else UploadDecision('resume', 0)) as probe, \
                         patch('youtube_resume._send_status_probe', return_value=complete) as send, \
                         patch('youtube_resume.check_authenticated_video', side_effect=verify) as video:
                        result = execute_reserved_upload_chunk(db, **args)
                        self.assertEqual(result.action, expected)
                        self.assertEqual(probe.call_count, int(general_limit > 1))
                        self.assertEqual(send.call_count, int(general_limit > 1 and not initial_complete))
                        self.assertEqual(video.call_count, int(opt_in and general_limit > 1))
                    if general_limit > 1:
                        self.assertEqual(db.execute('SELECT general_units,upload_units FROM youtube_quota_attempts').fetchone(),
                                         (1+int(opt_in), 2))
                    exists = db.execute("SELECT count(*) FROM sqlite_master WHERE name='youtube_upload_receipts'").fetchone()[0]
                    self.assertEqual(bool(exists), expected == 'receipt_recorded')
                    if exists:
                        self.assertEqual(db.execute('SELECT video_id FROM youtube_upload_receipts').fetchone(), (video_id,))
                    self.assertEqual(db.execute('SELECT count(*) FROM youtube_probe_claims').fetchone(), (0,))


class ReviewedVideoMetadataTests(unittest.TestCase):
    def setUp(self):
        from youtube_resume import prepare_upload_metadata
        self.video_id = 'abcDEF_123-'
        self.channel = 'UC' + 'a'*22
        self.metadata = dict(title='Reviewed lesson', description='Original description',
                             category_id='27', privacy='private', made_for_kids=False,
                             realistic_synthetic_media=True, paid_placement=False,
                             notify_subscribers=False)
        _, _, self.digest = prepare_upload_metadata(**self.metadata)
        self.response = {'items': [{'id': self.video_id,
            'snippet': {'channelId': self.channel, 'title': self.metadata['title'],
                        'description': self.metadata['description'], 'categoryId': '27'},
            'status': {'uploadStatus': 'processed', 'privacyStatus': 'private',
                       'selfDeclaredMadeForKids': False, 'madeForKids': False},
            'processingDetails': {'processingStatus': 'succeeded'},
            'paidProductPlacementDetails': {'hasPaidProductPlacement': False}}]}

    def classify(self, response=None, digest=None, metadata=None):
        from youtube_resume import verify_reviewed_video_metadata
        return verify_reviewed_video_metadata(expected_id=self.video_id,
            expected_channel=self.channel,
            reviewed_metadata_sha256=self.digest if digest is None else digest,
            response=self.response if response is None else response,
            **(self.metadata if metadata is None else metadata))

    def test_readable_match_does_not_require_write_only_synthetic_echo(self):
        self.assertEqual(self.classify(), 'reviewed_readable_metadata_matched')
        self.response['items'][0]['status']['containsSyntheticMedia'] = False
        self.assertEqual(self.classify(), 'reviewed_readable_metadata_matched')

    def test_exact_review_includes_unreadable_request_fields(self):
        for field in ('notify_subscribers', 'realistic_synthetic_media'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.classify(metadata={**self.metadata, field: not self.metadata[field]})
        with self.assertRaises(ValueError):
            self.classify(digest='0'*64)

    def test_privacy_audience_schedule_and_readable_metadata_fail_closed(self):
        import copy
        for part, field, value in (
                ('snippet', 'title', 'Changed title'),
                ('snippet', 'description', None),
                ('snippet', 'categoryId', 27),
                ('status', 'privacyStatus', 'public'),
                ('status', 'privacyStatus', 'unlisted'),
                ('status', 'publishAt', '2027-01-01T00:00:00Z'),
                ('status', 'selfDeclaredMadeForKids', 0),
                ('status', 'madeForKids', True),
                ('paidProductPlacementDetails', 'hasPaidProductPlacement', None)):
            with self.subTest(part=part, field=field):
                response = copy.deepcopy(self.response)
                response['items'][0][part][field] = value
                self.assertEqual(self.classify(response), 'metadata_mismatch_or_unverified')
        self.response['items'][0].pop('paidProductPlacementDetails')
        self.assertEqual(self.classify(), 'metadata_mismatch_or_unverified')

    def test_wait_failure_and_wrong_identity_are_not_acceptance(self):
        video = self.response['items'][0]
        video['status']['uploadStatus'] = 'uploaded'
        video['processingDetails']['processingStatus'] = 'processing'
        self.assertEqual(self.classify(), 'wait_processing')
        video['status']['privacyStatus'] = 'public'
        self.assertEqual(self.classify(), 'metadata_mismatch_or_unverified')
        video['status']['uploadStatus'] = 'rejected'
        self.assertEqual(self.classify(), 'blocked_provider_failure')
        video['snippet']['channelId'] = 'UC' + 'b'*22
        self.assertEqual(self.classify(), 'reconcile')


class ReservedReviewedMetadataTests(unittest.TestCase):
    def test_receipt_bound_readable_metadata_is_optional_and_quota_guarded(self):
        import sqlite3, tempfile, copy
        from pathlib import Path
        from contextlib import closing
        from unittest.mock import patch
        from youtube_resume import (prepare_upload_metadata, bind_upload_session,
            record_upload_receipt, reconcile_reserved_recorded_upload)
        channel = 'UC' + 'a'*22
        video_id = 'abcDEF_123-'
        url = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=fictional'
        metadata = dict(title='Reviewed lesson', description='Original description',
            category_id='27', privacy='private', made_for_kids=False,
            realistic_synthetic_media=True, paid_placement=False, notify_subscribers=False)
        _, _, digest = prepare_upload_metadata(**metadata)
        response = {'items': [{'id': video_id,
            'snippet': {'channelId': channel, 'title': metadata['title'],
                'description': metadata['description'], 'categoryId': '27'},
            'status': {'uploadStatus': 'processed', 'privacyStatus': 'private',
                'selfDeclaredMadeForKids': False, 'madeForKids': False},
            'processingDetails': {'processingStatus': 'succeeded'},
            'paidProductPlacementDetails': {'hasPaidProductPlacement': False}}]}
        for case, expected in (
            ('match', 'reviewed_readable_metadata_matched'),
            ('changed_review', 'metadata_mismatch_or_unverified'),
            ('changed_provider', 'metadata_mismatch_or_unverified'),
            ('receipt_changed', 'reconcile'),
            ('rollover', 'reconcile'),
            ('quota', 'reconcile')):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/'private.sqlite'
                with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(path)) as other:
                    bind_upload_session(db, expected_channel=channel, observed_channel=channel,
                        media_sha256='a'*64, metadata_sha256=digest, total=100, session_url=url)
                    record_upload_receipt(db, channel=channel, observed_channel=channel,
                        media_sha256='a'*64, metadata_sha256=digest, session_url=url, video_id=video_id)
                    db.commit()
                    payload = copy.deepcopy(response)
                    review = dict(metadata)
                    if case == 'changed_review':
                        review['notify_subscribers'] = True
                    if case == 'changed_provider':
                        payload['items'][0]['status']['privacyStatus'] = 'public'
                    day = ['2026-12-20']
                    def read(**kwargs):
                        self.assertIn('paidProductPlacementDetails', kwargs['path'])
                        self.assertTrue(kwargs['path'].endswith('id=' + video_id))
                        if case == 'receipt_changed':
                            other.execute("UPDATE youtube_upload_receipts SET video_id='xyzDEF_123-'")
                            other.commit()
                        if case == 'rollover':
                            day[0] = '2026-12-21'
                        return payload
                    with patch('youtube_resume._pacific_quota_day', side_effect=lambda: day[0]), \
                         patch('youtube_resume.check_authenticated_channel', return_value='matched_expected_channel') as own, \
                         patch('youtube_resume._read_youtube_resource', side_effect=read) as fetch, \
                         patch('youtube_resume._send_status_probe') as send:
                        actual = reconcile_reserved_recorded_upload(db,
                            project_id='project-a', attempt_id='first', general_limit=1 if case == 'quota' else 10,
                            upload_limit=10, access_token='fictional-token', expected_channel=channel,
                            media_sha256='a'*64, metadata_sha256=digest, reviewed_metadata=review)
                        self.assertEqual(actual, expected)
                        self.assertEqual(own.call_count, int(case not in ('quota', 'changed_review')))
                        self.assertEqual(fetch.call_count, own.call_count)
                        send.assert_not_called()
                    self.assertEqual(db.execute('SELECT count(*) FROM youtube_upload_receipts').fetchone(), (1,))



if __name__ == '__main__': unittest.main()
