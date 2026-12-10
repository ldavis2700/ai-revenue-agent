#!/usr/bin/env node
// Offline source preflight for an independently staged test copy.
// Usage: node scripts/check_isolated_intake.mjs /path/to/staged-copy https://test-reviewer-host.example
// No network, deploys, submissions, dispatch or credential access.
// A pass is NOT proof of hosted identity, credentials, database isolation or reviewer receipt.
import {readFileSync} from "node:fs";
import {join} from "node:path";
function inspectIsolation({html,worker,intake,handler,adapter,api,web}) {
  const errors=[];
  const prodApi="https://wuzmqruxdclstezitsbf.supabase.co";
  const prodWeb=["https://apex-content-worker-production.up.railway.app","https://ai-revenue-agent-seven.vercel.app"];
  const check=(condition,label)=>{if(!condition)errors.push(label)};
  check(api==="https://cucvayuoqowkqxojkaem.supabase.co","api_must_be_existing_dry_run_project");
  check(/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(web)&&!prodWeb.includes(web)&&web!==prodApi&&web!==api,"explicit_nonproduction_https_origin_required");
  const endpoints=[...html.matchAll(/data-lead-endpoint="([^"]+)"/g)].map(m=>m[1]);
  check(endpoints.length===1&&endpoints[0]===api+"/functions/v1/revenue-inbound","form_must_target_dry_run_function_only");
  const csp=[...worker.matchAll(/\bconnect-src\s+([^;]+);/g)].map(m=>m[1].trim());
  check(csp.length===1&&csp[0]===api,"csp_must_allow_only_dry_run_api");
  const originBlock=intake.match(/export function isAllowedLeadOrigin\(origin\)\s*\{([^}]+)\}/);
  check(!!originBlock&&originBlock[1].trim()===`return origin === "${web}";`,"origin_allowlist_must_contain_only_test_origin");
  check(![html,worker,intake,handler,adapter].some(s=>s.includes(prodApi)),"production_api_literal_present");
  check(!prodWeb.some(s=>intake.includes(s)),"production_origin_allowed");
  check(html.includes("payload.consent_version = 'contact-v1'")&&intake.includes('CONTACT_CONSENT_VERSION = "contact-v1"')&&adapter.includes("CONTACT_CONSENT_VERSION = 'contact-v1'")&&handler.includes("consent_version: CONTACT_CONSENT_VERSION"),"consent_version_mismatch");
  check(intake.includes("payload.consent_version !== CONTACT_CONSENT_VERSION")&&adapter.includes("payload.get('consent_version') != CONTACT_CONSENT_VERSION"),"missing_or_stale_version_not_explicitly_rejected");
  check(handler.includes(`if (url !== "${api}") return json({ accepted: false, errors: ["isolated_project_required"] }, 503, origin);`),"runtime_project_guard_missing");
  check(adapter.includes("DB_PATH = None")&&!adapter.includes("/files/data/revenue_agent.db")&&adapter.includes("fixture_requires_no_persist")&&adapter.includes("explicit isolated test database required"),"python_fixture_persistence_guard_missing");
  check(html.includes("Online checkout is paused")&&!/buy\.stripe\.com|checkout\.stripe\.com/i.test(html),"checkout_not_confirmed_paused");
  return errors;
}
const [root,web]=process.argv.slice(2);
if(!root||!web){console.error("Explicit staged-copy directory and test origin required");process.exit(2);}
try {
  const [html,worker,intake,handler,adapter]=["sales/offer.html","content_worker.py","supabase/functions/revenue-inbound/lead-intake.mjs","supabase/functions/revenue-inbound/index.ts","scripts/capture_inbound_lead.py"].map(p=>readFileSync(join(root,p),"utf8"));
  const errors=inspectIsolation({html,worker,intake,handler,adapter,api:"https://cucvayuoqowkqxojkaem.supabase.co",web});
  console.log(JSON.stringify({sourcePreflight:errors.length===0,errors,hostedAcceptance:false}));
  process.exitCode=errors.length?1:0;
} catch {console.error("Required staged source missing or unreadable");process.exitCode=2;}
