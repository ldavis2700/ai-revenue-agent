"""Checker-to-inquiry campaign regression; no network or customer data."""
from pathlib import Path
import shutil
import subprocess
import unittest

CHECKER = Path(__file__).resolve().parents[1] / "sales" / "customer-reply-checker.html"

class CheckerCampaignTests(unittest.TestCase):
    def test_static_fallback_and_navigation(self):
        html = CHECKER.read_text(encoding="utf-8")
        self.assertIn('id="preview-inquiry-link" href="/?utm_source=railway&amp;utm_medium=qa_checker&amp;utm_campaign=reply_safety#lead-form"', html)
        self.assertIn("if(previewLink)previewLink.href=inquiryHref(window.location.search);", html)

    @unittest.skipUnless(shutil.which("node"), "Node required for JS helper")
    def test_only_exact_campaign_is_forwarded(self):
        html = CHECKER.read_text(encoding="utf-8")
        start = html.index("function inquiryHref(search){")
        end = html.index("const previewLink=", start)
        helper = html[start:end]
        checks = """
const assert=require('node:assert/strict');
const yes='/?utm_source=youtube&utm_medium=organic&utm_campaign=human_review_support#lead-form',no='/?utm_source=railway&utm_medium=qa_checker&utm_campaign=reply_safety#lead-form';
const tag='?utm_source=youtube&utm_medium=organic&utm_campaign=human_review_support';
const tests=[['',no],[tag,yes],[tag+'&email=private%40example.test&next=https://evil.test',yes],[tag+'&utm_source=other',no],['?utm_source=youtube&utm_medium=organic',no],[tag.replace('organic','paid'),no],[tag.replace('youtube','https://evil.test'),no],[tag.replace('human_review_support','%3Cscript%3E'),no],[tag.replace('youtube','YOUTUBE'),no],['?utm_campaign=human_review_support&utm_source=youtube&utm_medium=organic',yes],[tag+'&utm_campaign=human_review_support',no]];
for(const [input,expected] of tests)assert.equal(inquiryHref(input),expected);
"""
        subprocess.run(["node", "-e", helper + checks], check=True, timeout=10)

if __name__ == "__main__":
    unittest.main()
