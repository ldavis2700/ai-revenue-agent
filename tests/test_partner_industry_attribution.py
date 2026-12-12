"""Offline regression for partner-to-industry attribution (no requests)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

PAGE = Path(__file__).resolve().parents[1] / "sales" / "industries.html"


class PartnerIndustryAttributionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node required for JS regression")
    def test_exact_partner_tuple_only(self):
        html = PAGE.read_text(encoding="utf-8")
        script = re.search(r"<script>\s*(// Preserve the exact published partner referral.*?)(?:</script>)", html, re.S)
        self.assertIsNotNone(script)
        ctas = re.findall(r'<a class="cta[^"]*" href="([^"]+)"', html)
        self.assertEqual(len(ctas), 6)
        self.assertEqual(ctas[0], "/home-services")
        self.assertTrue(all(x.startswith("/?utm_source=industries&") for x in ctas[1:]))
        harness = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const good='utm_source=partner&utm_medium=referral&utm_campaign=partner-program';
const originals=[...CTAS,'https://example.invalid/','/privacy'];
function trial(query) {
  const links=originals.map(href=>({href,getAttribute(){return href}}));
  vm.runInNewContext(SCRIPT,{URLSearchParams,window:{location:{search:query}},
    document:{querySelectorAll(selector){assert.equal(selector,'a.cta');return links}}});
  return links.map(x=>x.href);
}
const actual=trial(good+'&email=someone%40example.test&next=https%3A%2F%2Fexample.invalid');
assert.equal(actual[0],'/home-services?'+good);
for(const x of actual.slice(1,6)) assert.equal(x,'/?'+good);
assert.equal(actual[6],originals[6]);
assert.equal(actual[7],originals[7]);
for(const q of ['', 'utm_source=industries','utm_source=partner&utm_medium=referral',
  good+'&utm_source=other',good+'&utm_campaign=partner-program',
  good.replace('partner-program','unrelated'),good.replace('referral','other')])
  assert.deepEqual(trial(q), originals);
"""
        script_input = "const CTAS=" + json.dumps(ctas) + ";\nconst SCRIPT=" + json.dumps(script.group(1)) + ";\n" + harness
        subprocess.run(["node", "-e", script_input], check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
