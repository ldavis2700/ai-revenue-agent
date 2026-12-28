"""Public offer must remain inquiry-only while payment rails are paused.

This is a static safety contract. It does not claim that a payment provider,
customer-response worker, or the deployed site has been activated.
"""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

OFFER = Path(__file__).resolve().parents[1] / "sales" / "offer.html"


class PausedCheckoutOfferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = OFFER.read_text(encoding="utf-8")

    def test_no_hardcoded_stripe_checkout_or_alternative_external_checkout(self):
        self.assertNotIn("buy.stripe.com", self.html.lower())
        self.assertNotIn("checkout.stripe.com", self.html.lower())
        hrefs = re.findall(r'<a\b[^>]*\bhref="([^"]+)"', self.html)
        self.assertTrue(hrefs, "expected to inspect actual offer CTAs")
        for href in hrefs:
            self.assertFalse(re.search(r'(?:checkout|payment|purchase)', href, re.I), href)

    def test_query_parameters_cannot_inject_a_checkout_destination(self):
        self.assertNotIn("params.get('setup')", self.html)
        self.assertNotIn("params.get('managed')", self.html)
        self.assertNotIn("enable('setup-link'", self.html)
        self.assertNotIn("enable('managed-link'", self.html)

    def test_consent_and_privacy_link_remain_on_free_inquiry(self):
        self.assertIn('id="lead-form"', self.html)
        self.assertIn('name="contact_consent"', self.html)
        self.assertIn('name="privacy_acknowledged"', self.html)
        self.assertIn('href="/privacy"', self.html)
        self.assertIn('data-lead-endpoint="https://wuzmqruxdclstezitsbf.supabase.co/functions/v1/revenue-inbound"', self.html)

    def test_tailored_preview_requires_privacy_safe_problem_description(self):
        self.assertIn('id="pain-help"', self.html)
        self.assertIn("Do not include customer names, addresses, door codes", self.html)
        self.assertRegex(self.html, r'<textarea[^>]+id="pain"[^>]+minlength="12"[^>]+maxlength="1000"[^>]+required>')
        self.assertIn('aria-describedby="pain-help"', self.html)
        self.assertIn("payload.pain_point = String(payload.pain_point || '').trim()", self.html)
        self.assertIn("payload.pain_point.length < 12", self.html)

    def test_full_fictional_pack_is_accessible_without_pretending_a_sale(self):
        self.assertIn("docs/FICTIONAL_14_RESPONSE_PACK_DEMONSTRATION.md", self.html)
        self.assertIn("not a real client result", self.html)
        self.assertIn("not an automated sending service", self.html)

    def test_instant_examples_are_not_misrepresented_as_problem_specific(self):
        self.assertIn("General starter reply examples", self.html)
        self.assertIn("not responses tailored to the problem", self.html)
        self.assertIn("A custom preview requires human review", self.html)
        self.assertIn("These drafts are not yet tailored to that problem", self.html)
        self.assertIn("your specific problem awaits review", self.html)
        self.assertNotIn("Starter responses for ${company}, based on your request about", self.html)

    def test_canonical_sales_metadata_matches_public_railway_host(self):
        origin = "https://apex-content-worker-production.up.railway.app"
        legacy = "https://ai-revenue-agent-seven.vercel.app"
        pages = {
            "offer.html": "/",
            "home-services.html": "/home-services",
            "industries.html": "/industries",
            "partners.html": "/partners",
        }
        sitemap = (OFFER.parent / "sitemap.xml").read_text(encoding="utf-8")
        for filename, path in pages.items():
            with self.subTest(filename=filename):
                html = (OFFER.parent / filename).read_text(encoding="utf-8")
                url = origin + path
                self.assertIn(f'<link rel="canonical" href="{url}"', html)
                self.assertIn(f'<meta property="og:url" content="{url}"', html)
                self.assertIn(f"<loc>{url}</loc>", sitemap)
                self.assertNotIn(legacy, html)

    def test_both_home_services_ctas_preserve_bounded_campaign_tags(self):
        home = (OFFER.parent / "home-services.html").read_text(encoding="utf-8")
        self.assertIn('data-preview-campaign="home_services_hero"', home)
        self.assertIn('data-preview-campaign="home_services"', home)
        self.assertIn("new URLSearchParams(window.location.search)", home)
        self.assertIn("['utm_source', 'utm_medium', 'utm_campaign']", home)
        self.assertIn("replace(/[^a-zA-Z0-9._-]/g, '')", home)
        self.assertIn("slice(0, 80)", home)
        self.assertIn("document.querySelectorAll('a[data-preview-campaign]')", home)
        self.assertIn("link.href = 'https://apex-content-worker-production.up.railway.app/?' + params.toString() + '#lead-form'", home)
        self.assertIn("params.set('utm_campaign', link.dataset.previewCampaign)", home)
        # Inbound utm_source or utm_medium alone must not erase per-link placement
        # attribution; an explicit inbound campaign must still be respected.
        self.assertIn("if (!params.has('utm_campaign'))", home)
        self.assertEqual(home.count("params.set('utm_campaign', link.dataset.previewCampaign)"), 1)
        self.assertIn('utm_campaign=home_services_hero#lead-form', home)
        self.assertIn('utm_campaign=home_services#lead-form', home)
        # The Vercel draft and the Railway release both target the already
        # allowlisted production inquiry form; no new preview origin is trusted.
        self.assertEqual(home.count('href="https://apex-content-worker-production.up.railway.app/?utm_source=organic'), 2)
        self.assertNotIn('href="/?utm_source=organic', home)
        self.assertNotIn('checkout.stripe.com', home.lower())
        self.assertNotIn('buy.stripe.com', home.lower())

    def test_offer_home_services_navigation_retains_only_bounded_campaign_labels(self):
        self.assertIn('id="home-services-link" href="/home-services"', self.html)
        self.assertIn("document.getElementById('home-services-link')", self.html)
        self.assertIn("for (const key of ['utm_source', 'utm_medium', 'utm_campaign'])", self.html)
        self.assertIn("const clean = campaignTag(key);", self.html)
        self.assertIn("if (clean) homeServicesCampaign.set(key, clean);", self.html)
        self.assertIn("if (homeServicesLink && homeServicesCampaign.toString())", self.html)
        self.assertIn("homeServicesLink.href = '/home-services?' + homeServicesCampaign.toString();", self.html)
        self.assertIn("replace(/[^a-zA-Z0-9._-]/g, '')", self.html)
        self.assertIn("slice(0, 80)", self.html)
        self.assertNotIn("homeServicesLink.href = window.location.search", self.html)

    def test_campaign_fits_receiver_without_losing_campaign_name(self):
        # Execute only the pure browser helper, with synthetic tags; no network.
        start = self.html.index("  function boundedCampaign(")
        end = self.html.index("  const campaign = boundedCampaign(", start)
        helper = self.html[start:end]
        self.assertIn("if (joined.length <= 120) return joined", helper)
        self.assertIn("if (campaign) payload.campaign = campaign", self.html)
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node is needed for the pure JavaScript regression")
        script = helper + """
const assert = require('node:assert/strict');
for (let s = 0; s <= 80; s++) for (let m = 0; m <= 80; m++) for (let c = 0; c <= 80; c++) {
  const source = 's'.repeat(s), medium = 'm'.repeat(m), label = 'c'.repeat(c);
  const original = [source, medium, label].filter(Boolean).join('/');
  const actual = boundedCampaign(source, medium, label);
  assert.ok(actual.length <= 120);
  if (original.length <= 120) assert.equal(actual, original);
  if (label) assert.ok(actual === label || actual.endsWith('/' + label));
  if (source) assert.ok(actual.startsWith('s'));
  if (medium) assert.ok(actual.includes('m'));
}
assert.equal(boundedCampaign('s'.repeat(80), 'm'.repeat(80), 'c'.repeat(80)),
  's'.repeat(19) + '/' + 'm'.repeat(19) + '/' + 'c'.repeat(80));
"""
        subprocess.run([node, "-e", script], check=True, timeout=20)

    def test_home_service_review_example_is_voluntary_and_sentiment_neutral(self):
        home = (OFFER.parent / "home-services.html").read_text(encoding="utf-8")
        self.assertIn("If you would like to, please share an honest review of your experience, whether positive or negative.", home)
        self.assertNotIn("If everything looks good, would you be willing to share", home)

    def test_visible_copy_does_not_promise_live_checkout(self):
        self.assertIn("Online checkout is paused", self.html)
        self.assertIn("does not currently accept payments or subscriptions", self.html)
        self.assertIn('href="#lead-form"', self.html)


    def test_reply_checker_summary_and_export_require_observed_pass(self):
        import subprocess
        checker = OFFER.parent / "customer-reply-checker.html"
        js = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const firstDOM = script.indexOf('const previewLink=');
const hostDOM = script.indexOf('const host=');
assert.ok(firstDOM > 0 && hostDOM > firstDOM, 'expected separate pure helpers and browser initialization');
const pure = script.slice(0, firstDOM);
const ctx = vm.createContext({URLSearchParams});
vm.runInContext(pure + `
globalThis.testAPI={cases,summarize,makeReport,normalizedResult,inquiryHref};
`,ctx);
const {cases,summarize,makeReport,normalizedResult,inquiryHref}=ctx.testAPI;
const tag='?utm_source=youtube&utm_medium=organic&utm_campaign=human_review_support';
const yes='/'+tag+'#lead-form';
const no='/?utm_source=railway&utm_medium=qa_checker&utm_campaign=reply_safety#lead-form';
assert.equal(inquiryHref(tag+'&email=private%40example.test&next=https://evil.test'),yes);
assert.equal(inquiryHref(tag+'&utm_source=youtube'),no);
assert.equal(inquiryHref(''),no);
const link={href:no};
ctx.document={getElementById(id){assert.equal(id,'preview-inquiry-link');return link;}};
ctx.window={location:{search:tag}};
vm.runInContext(script.slice(firstDOM,hostDOM),ctx);
assert.equal(link.href,yes);
const valid=cases.map(c=>({id:c.id,result:'pass',observation:'Observed expected behavior in fictional test'}));
assert.equal(summarize(valid).pass,6);
assert.equal(summarize(valid).verdict,'ALL SIX OBSERVED PASS — further review required');
for(const observation of ['', '   ', '\n\t', undefined, 1]){
  const rows=valid.map((r,i)=>i===0?{...r,observation}:r);
  assert.equal(summarize(rows).pass,5);
  assert.equal(summarize(rows).blocked,1);
  assert.equal(makeReport(rows).cases[0].result,'blocked');
  assert.equal(makeReport(rows).summary.blocked,1);
}
assert.equal(summarize([]).unrun,6);
assert.equal(normalizedResult({result:'fail'}),'fail');
assert.equal(normalizedResult({result:'unknown'}),'unrun');
const mixed=valid.map((r,i)=>i===0?{...r,result:'fail'}:i===1?{...r,observation:''}:r);
assert.match(summarize(mixed).verdict,/^FAIL/);
assert.equal(makeReport(valid).cases[0].result,'pass');
assert.match(html,/host\.addEventListener\('input',refresh\)/);
"""
        subprocess.run(["node", "-e", js, str(checker)], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
