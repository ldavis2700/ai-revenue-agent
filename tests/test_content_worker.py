import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('content_worker',Path(__file__).parents[1]/'content_worker.py')
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class ContentWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.old=c.STATE;c.STATE=Path(self.temp.name)/'state';c.STOP=threading.Event();c.initialize()
        self.jobs=Path(self.temp.name)/'jobs';self.jobs.mkdir()
        self.m=json.loads(next((c.ROOT/'content/jobs').glob('*.json')).read_text());self.save()
    def tearDown(self):c.STATE=self.old;self.temp.cleanup()
    def save(self): (self.jobs/'job.json').write_text(json.dumps(self.m))
    def test_traversal_rejected(self):
        self.m['id']='../../escape'
        with self.assertRaises(ValueError):c.validate(self.m)
    def test_rights_required(self):
        self.m['original']=False
        with self.assertRaises(ValueError):c.validate(self.m)
    def test_input_limits(self):
        self.m['scenes'][0]['narration']='x'*241
        with self.assertRaises(ValueError):c.validate(self.m)
    def test_local_voice_allowlist_and_legacy_digest(self):
        self.m.pop('flite_voice', None)
        legacy = c.validate(self.m)
        self.assertEqual(c.narration_voice(self.m), 'slt')
        self.m['flite_voice']='slt'
        self.assertEqual(c.validate(self.m),legacy)
        self.m['flite_voice']='rms'
        self.assertEqual(c.narration_voice(self.m),'rms')
        self.assertNotEqual(c.validate(self.m),legacy)
        for bad in (None, True, ['rms'], {'voice':'rms'}, 'rms:loop=1', '/tmp/voice', ''):
            with self.subTest(voice=bad):
                self.m['flite_voice']=bad
                with self.assertRaisesRegex(ValueError,'invalid_voice'):c.validate(self.m)
    def test_completed_job_not_rendered_twice_after_restart(self):
        def fake(m,p):p.mkdir();(p/'video.mp4').write_bytes(b'video')
        with patch.object(c,'render',side_effect=fake) as render:
            c.cycle(self.jobs);c.initialize();c.cycle(self.jobs)
            self.assertEqual(render.call_count,1)
    def test_uncertain_job_requeued(self):
        c.ingest(self.jobs)
        with c.connect() as db:db.execute("UPDATE jobs SET status='rendering'")
        c.initialize()
        with c.connect() as db:self.assertEqual(db.execute('SELECT status FROM jobs').fetchone()[0],'queued')
    def test_immutable_job_change_not_executed(self):
        c.ingest(self.jobs);self.m['title']='Changed';self.save()
        with patch.object(c,'render') as render:c.cycle(self.jobs);render.assert_not_called()
    def test_duplicate_content_with_different_id_not_rendered(self):
        c.ingest(self.jobs);self.m['id']='another-id';self.save()
        with patch.object(c,'render') as render:c.cycle(self.jobs);render.assert_not_called()
    def test_failure_bounded_and_retry_delayed(self):
        with patch.object(c,'render',side_effect=RuntimeError()) as render:
            c.cycle(self.jobs);c.cycle(self.jobs);self.assertEqual(render.call_count,1)
            with c.connect() as db:db.execute('UPDATE jobs SET attempts=3,updated=0')
            c.cycle(self.jobs);self.assertEqual(render.call_count,1)
    def test_disk_full_never_discards_final_media(self):
        with patch.object(c,'disk_bytes',return_value=c.MAX_DISK+1),patch.object(c,'render') as render:
            c.cycle(self.jobs);render.assert_not_called()
    def test_storage_capacity_thresholds(self):
        from types import SimpleNamespace
        for used,free,reason in (
            (c.MAX_DISK,c.MIN_FREE_DISK,'available'),
            (c.MAX_DISK+1,c.MIN_FREE_DISK,'state_limit'),
            (c.MAX_DISK,c.MIN_FREE_DISK-1,'free_space'),
            (c.MAX_DISK+1,c.MIN_FREE_DISK-1,'state_limit+free_space'),
        ):
            with self.subTest(reason=reason), patch.object(c,'disk_bytes',return_value=used), patch.object(c.shutil,'disk_usage',return_value=SimpleNamespace(free=free)):
                result=c.storage_capacity()
                self.assertEqual(result['reason'],reason)
                self.assertEqual(result['blocked'],reason!='available')
                self.assertEqual(result['state_bytes'],used)
                self.assertEqual(result['free_bytes'],free)

    def test_storage_measurement_failure_preserves_queue_and_media(self):
        from io import StringIO
        from contextlib import redirect_stdout
        c.ingest(self.jobs)
        existing=c.STATE/'artifacts'/'preserve';existing.mkdir()
        media=existing/'video.mp4';media.write_bytes(b'original')
        output=StringIO()
        with patch.object(c,'disk_bytes',side_effect=OSError('/private/path')),patch.object(c,'render') as render,redirect_stdout(output):
            c.cycle(self.jobs)
            render.assert_not_called()
        events=[json.loads(line) for line in output.getvalue().splitlines()]
        event=next(e for e in events if e.get('event')=='content_storage_full')
        self.assertTrue(event['blocked'])
        self.assertEqual(event['reason'],'measurement_error')
        self.assertNotIn('/private/path',output.getvalue())
        self.assertEqual(media.read_bytes(),b'original')
        with c.connect() as db:
            self.assertEqual(tuple(db.execute('SELECT status,attempts FROM jobs').fetchone()),('queued',0))

    def test_storage_free_measurement_failure_is_not_zero(self):
        with patch.object(c,'disk_bytes',return_value=12),patch.object(c.shutil,'disk_usage',side_effect=OSError('private')):
            result=c.storage_capacity()
        self.assertTrue(result['blocked'])
        self.assertEqual(result['reason'],'measurement_error')
        self.assertEqual(result['state_bytes'],12)
        self.assertIsNone(result['free_bytes'])

    def test_pause_preserves_queue(self):
        (c.STATE/'pause').touch()
        with patch.object(c,'render') as render:c.cycle(self.jobs);render.assert_not_called()
    def test_combined_health_requires_worker_but_preserves_deliberate_pause(self):
        with c.connect() as db:db.execute('INSERT OR REPLACE INTO health VALUES (1,?)',(c.time.time(),))
        with patch.dict(c.os.environ,{'APEX_REVENUE_WORKER_ENABLED':'true'}):
            with patch('revenue_worker.status',return_value={'state':'waiting','healthy':False}):
                self.assertFalse(c.health()['healthy'])
            with patch('revenue_worker.status',return_value={'state':'paused','healthy':False}):
                self.assertTrue(c.health()['healthy'])
            with patch('revenue_worker.status',return_value={'state':'working','healthy':True,'private':'secret'}):
                self.assertTrue(c.health()['healthy'])
                self.assertNotIn('private',c.health()['revenue_worker'])
    def test_invalid_manifest_does_not_stop_other_jobs(self):
        (self.jobs/'bad.json').write_text('[]')
        self.assertEqual(len(c.ingest(self.jobs)),1)

class ContentImagePackagingTests(unittest.TestCase):
    def test_crawl_assets_are_included_in_container_build(self):
        root = Path(__file__).resolve().parents[1]
        dockerfile = (root / 'Dockerfile.content').read_text(encoding='utf-8')
        self.assertIn('COPY sales/robots.txt sales/sitemap.xml ./sales/', dockerfile)
        for filename in ('robots.txt', 'sitemap.xml'):
            self.assertTrue((root / 'sales' / filename).is_file())


class ContentHTTPTests(unittest.TestCase):
    save=ContentWorkerTests.save
    def setUp(self):
        ContentWorkerTests.setUp(self)
        self.server=c.HTTPServer(('127.0.0.1',0),c.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();ContentWorkerTests.tearDown(self)
    def test_artifact_visibility_and_daily_transfer_cap(self):
        c.ingest(self.jobs)
        path=c.STATE/'artifacts'/self.m['id'];path.mkdir();(path/'video.mp4').write_bytes(b'video')
        target=self.url+'/artifacts/'+self.m['id']+'/video.mp4'
        with self.assertRaises(HTTPError) as e:urlopen(target)
        self.assertEqual(e.exception.code,404)
        with c.connect() as db:db.execute("UPDATE jobs SET status='complete'")
        with patch.object(c,'MAX_EGRESS_DAY',5):
            self.assertEqual(urlopen(target).read(),b'video')
            with self.assertRaises(HTTPError) as e:urlopen(target)
            self.assertEqual(e.exception.code,429)
    def test_traversal_and_arbitrary_files_unavailable(self):
        for path in ['/artifacts/../../queue.db','/queue.db','/artifacts/abc/secret.txt',
                     '/sales/offer.html', '/content_worker.py', '/privacy/../queue.db',
                     '/%2e%2e/queue.db', '/.env']:
            with self.assertRaises(HTTPError) as e:urlopen(self.url+path)
            self.assertEqual(e.exception.code,404)
    def test_public_offer_is_checkout_paused_and_query_cannot_override_it(self):
        with urlopen(self.url+'/?setup=https://evil.example&managed=https://evil.example') as response:
            body=response.read().decode()
            self.assertIn('Online checkout is paused',body)
            self.assertIn('FREE_CUSTOMER_INQUIRY_TRACKER.csv',body)
            self.assertIn('FREE_CUSTOMER_INQUIRY_TRACKER_GUIDE.md',body)
            self.assertIn('without signing up or sharing customer information',body)
            self.assertNotIn('buy.stripe.com',body)
            self.assertNotIn('evil.example',body)
            self.assertNotIn('https://ai-revenue-agent-seven.vercel.app',body)
            self.assertIn(c.PUBLIC_ORIGIN,body)
            self.assertIn('frame-ancestors',response.headers['Content-Security-Policy'])
            self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
    def test_response_gap_audit_is_owned_safe_and_linked(self):
        for path in ('/response-gap-audit', '/response-gap-audit.html'):
            with urlopen(self.url+path+'?utm_source=public') as response:
                page=response.read().decode()
                self.assertEqual(response.status,200)
                self.assertIn('Free seven-day response gap audit',page)
                self.assertIn('aggregate counts only',page)
                self.assertIn('docs/cleaning-response-gap-audit.html',page)
                self.assertIn('Download raw file',page)
                self.assertIn('utm_source=railway',page)
                self.assertNotIn('fetch(',page)
                self.assertNotIn('localStorage',page)
                self.assertNotIn('buy.stripe.com',page)
                self.assertIn("frame-ancestors 'none'",response.headers['Content-Security-Policy'])
        with urlopen(self.url+'/') as response:
            self.assertIn('href="/response-gap-audit"',response.read().decode())
        with urlopen(self.url+'/home-services') as response:
            home_services=response.read().decode()
            self.assertIn('href="/response-gap-audit"',home_services)
            self.assertIn('aggregate counts only',home_services)
            self.assertIn('utm_campaign=home_services_hero#lead-form',home_services)
            self.assertLess(
                home_services.index('utm_campaign=home_services_hero#lead-form'),
                home_services.index('<h2>Messages tailored'))
            self.assertIn('No payment or subscription is required',home_services)
            self.assertNotIn('buy.stripe.com',home_services)
        with self.assertRaises(HTTPError) as exc:
            urlopen(self.url+'/sales/response-gap-audit.html')
        self.assertEqual(exc.exception.code,404)

    def test_customer_reply_checker_is_allowlisted_and_linked(self):
        for route in ('/customer-reply-checker', '/customer-reply-checker.html'):
            with urlopen(self.url+route+'?utm_source=public') as response:
                page=response.read().decode()
                self.assertEqual(response.status,200)
                self.assertIn('Six fictional test cases',page)
                self.assertIn('Export review as JSON',page)
                self.assertIn('utm_campaign=reply_safety#lead-form',page)
                self.assertIn('not a certification',page)
                for forbidden in ('fetch(', 'localStorage', 'buy.stripe.com'):
                    self.assertNotIn(forbidden,page)
                self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        with urlopen(self.url+'/') as response:
            self.assertIn('href="/customer-reply-checker"',response.read().decode())
        with urlopen(self.url+'/sitemap.xml') as response:
            self.assertIn('<loc>'+c.PUBLIC_ORIGIN+'/customer-reply-checker</loc>',response.read().decode())
        with self.assertRaises(HTTPError) as exc:
            urlopen(self.url+'/sales/customer-reply-checker.html')
        self.assertEqual(exc.exception.code,404)

    def test_quote_followup_checker_has_exact_routes_and_consented_preview(self):
        for route in ('/quote-followup-checker', '/quote-followup-checker.html'):
            with urlopen(self.url+route+'?utm_source=public') as response:
                page=response.read().decode()
                self.assertEqual(response.status,200)
                self.assertIn('Quote follow-up checker',page)
                self.assertIn('utm_campaign=quote_followup#lead-form',page)
                self.assertIn('Fictional example',page)
                self.assertIn('does not pass your entered conditions',page)
                for forbidden in ('fetch(', 'localStorage', 'buy.stripe.com'):
                    self.assertNotIn(forbidden,page)
                self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
            with urlopen(Request(self.url+route,method='HEAD')) as response:
                self.assertEqual(response.status,200)
                self.assertEqual(response.read(),b'')
        with urlopen(self.url+'/home-services') as response:
            self.assertIn('href="/quote-followup-checker"',response.read().decode())
        with urlopen(self.url+'/sitemap.xml') as response:
            self.assertIn('<loc>'+c.PUBLIC_ORIGIN+'/quote-followup-checker</loc>',response.read().decode())
        for route in ('/sales/quote-followup-checker.html','/content/resources/quote-followup-checker.html','/quote-followup-checker/../queue.db'):
            with self.assertRaises(HTTPError) as exc:
                urlopen(self.url+route)
            self.assertEqual(exc.exception.code,404)

    def test_free_search_discovery_routes_are_exact_and_bounded(self):
        with urlopen(self.url+'/robots.txt') as response:
            robots=response.read().decode()
            self.assertEqual(response.headers['Content-Type'],'text/plain; charset=utf-8')
            self.assertIn('Sitemap: '+c.PUBLIC_ORIGIN+'/sitemap.xml',robots)
            self.assertIn('Disallow: /artifacts/',robots)
            self.assertNotIn('buy.stripe.com',robots)
        with urlopen(self.url+'/sitemap.xml') as response:
            sitemap=response.read().decode()
            self.assertEqual(response.headers['Content-Type'],'application/xml; charset=utf-8')
            self.assertIn('<loc>'+c.PUBLIC_ORIGIN+'/home-services</loc>',sitemap)
            self.assertIn('<loc>'+c.PUBLIC_ORIGIN+'/response-gap-audit</loc>',sitemap)
            self.assertNotIn('<lastmod>',sitemap)
        with patch.object(c,'MAX_EGRESS_DAY',1):
            for route in ('/robots.txt','/sitemap.xml'):
                with urlopen(Request(self.url+route,method='HEAD')) as response:
                    self.assertEqual(response.status,200)
                    self.assertEqual(response.read(),b'')
            with self.assertRaises(HTTPError) as exc:urlopen(self.url+'/sitemap.xml')
            self.assertEqual(exc.exception.code,429)
        for path in ('/sales/robots.txt','/sales/sitemap.xml','/sitemap.xml/../queue.db'):
            with self.assertRaises(HTTPError) as exc:urlopen(self.url+path)
            self.assertEqual(exc.exception.code,404)

    def test_all_public_pages_and_legacy_privacy_alias_are_served(self):
        for path in c.PUBLIC_PAGES:
            with urlopen(self.url+path+'?utm_source=test') as response:
                self.assertEqual(response.status,200)
                self.assertIn(b'<!doctype html>',response.read().lower())
    def test_public_pages_respect_shared_transfer_cap_without_breaking_health(self):
        with patch.object(c,'MAX_EGRESS_DAY',1):
            with self.assertRaises(HTTPError) as exc:urlopen(self.url+'/')
            self.assertEqual(exc.exception.code,429)
            with c.connect() as db:
                db.execute('INSERT INTO health VALUES (1,?)',(c.time.time(),))
                self.assertEqual(db.execute('SELECT bytes FROM egress').fetchone()[0],0)
            self.assertTrue(json.load(urlopen(self.url+'/health'))['healthy'])
    def test_missing_or_oversized_public_asset_fails_closed(self):
        with patch.object(c,'ROOT',Path(self.temp.name)):
            with self.assertRaises(HTTPError) as exc:urlopen(self.url+'/')
            self.assertEqual(exc.exception.code,503)
            sales=Path(self.temp.name)/'sales';sales.mkdir()
            (sales/'offer.html').write_bytes(b'x'*100001)
            with self.assertRaises(HTTPError) as exc:urlopen(self.url+'/')
            self.assertEqual(exc.exception.code,503)
    def test_head_checks_public_pages_and_health_without_transferring_body(self):
        with patch.object(c, 'MAX_EGRESS_DAY', 1):
            for route in ('/', '/offer.html', '/privacy', '/home-services'):
                with urlopen(Request(self.url+route+'?utm_source=monitor', method='HEAD')) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), b'')
                    self.assertGreater(int(response.headers['Content-Length']), 0)
                    self.assertIn('frame-ancestors', response.headers['Content-Security-Policy'])
            with c.connect() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM egress').fetchone()[0], 0)
                db.execute('INSERT OR REPLACE INTO health VALUES (1,?)', (c.time.time(),))
            with urlopen(Request(self.url+'/health', method='HEAD')) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), b'')
                self.assertGreater(int(response.headers['Content-Length']), 0)
            with self.assertRaises(HTTPError) as exc:
                urlopen(self.url+'/')
            self.assertEqual(exc.exception.code, 429)

    def test_head_artifact_requires_completed_job_and_does_not_consume_egress(self):
        c.ingest(self.jobs)
        path=c.STATE/'artifacts'/self.m['id'];path.mkdir()
        (path/'video.mp4').write_bytes(b'video')
        url=self.url+'/artifacts/'+self.m['id']+'/video.mp4'
        with self.assertRaises(HTTPError) as exc:
            urlopen(Request(url, method='HEAD'))
        self.assertEqual(exc.exception.code,404)
        with c.connect() as db:
            db.execute("UPDATE jobs SET status='complete'")
        with patch.object(c, 'MAX_EGRESS_DAY', 5):
            with urlopen(Request(url, method='HEAD')) as response:
                self.assertEqual(response.status,200)
                self.assertEqual(int(response.headers['Content-Length']),5)
                self.assertEqual(response.read(),b'')
            self.assertEqual(urlopen(url).read(),b'video')
            with self.assertRaises(HTTPError) as exc:
                urlopen(url)
            self.assertEqual(exc.exception.code,429)
        with self.assertRaises(HTTPError) as exc:
            urlopen(Request(self.url+'/queue.db',method='HEAD'))
        self.assertEqual(exc.exception.code,404)

    def test_stale_heartbeat_is_not_healthy(self):
        with self.assertRaises(HTTPError) as e:urlopen(self.url+'/health')
        self.assertEqual(e.exception.code,503)
        with c.connect() as db:db.execute('INSERT INTO health VALUES (1,?)',(c.time.time(),))
        self.assertTrue(json.load(urlopen(self.url+'/health'))['healthy'])
    def test_stalled_render_is_unhealthy_despite_fresh_heartbeat(self):
        c.ingest(self.jobs)
        with c.connect() as db:
            db.execute('INSERT INTO health VALUES (1,?)',(c.time.time(),))
            db.execute("UPDATE jobs SET status='rendering',updated=?",
                       (c.time.time()-2000,))
        with self.assertRaises(HTTPError) as exc:
            urlopen(self.url+'/health')
        self.assertEqual(exc.exception.code,503)
        details=json.load(exc.exception)
        self.assertTrue(details['rendering_overdue'])
        self.assertFalse(details['healthy'])

    def test_active_render_remains_healthy(self):
        c.ingest(self.jobs)
        with c.connect() as db:
            db.execute('INSERT INTO health VALUES (1,?)',(c.time.time(),))
            db.execute("UPDATE jobs SET status='rendering',updated=?",
                       (c.time.time()-60,))
        details=json.load(urlopen(self.url+'/health'))
        self.assertTrue(details['healthy'])
        self.assertFalse(details['rendering_overdue'])


if __name__=='__main__':unittest.main()
