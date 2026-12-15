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
                with self.assertRaisesRegex(ValueError, '^invalid upload session endpoint unittest.main()
):
                    validate_session_url(bad)

if __name__ == '__main__': unittest.main()
