#!/usr/bin/env node
// Offline preparation of a five-file test-only source fixture. Not deployable,
// not a hosted identity check. Never run content_worker.py from this copy.
// Usage: node scripts/stage_isolated_intake_fixture.mjs <pinned-copy> <new-output-dir> <approved-test-https-origin>
import {readFileSync, mkdirSync, writeFileSync, existsSync, realpathSync} from "node:fs";
import {join, resolve, dirname, relative} from "node:path";
import {createHash} from "node:crypto";
// Exact Git blobs independently retrieved at 004f2766172f6fc8f4c6f58853d357196ed4c7e9. A change requires a reviewed new pin.
const sourcePins={
  "sales/offer.html": "33335bc36b77dcd4cb9e5feb236588408b91e8d2",
  "content_worker.py": "ab64eb53b16a0cc5bb1512c6283877014b619440",
  "supabase/functions/revenue-inbound/lead-intake.mjs": "5da321c523c018d964e652a33d6a257ef0fcabf9",
  "supabase/functions/revenue-inbound/index.ts": "3740d8f17455f965b16b21eeae88b0675d93567e",
  "scripts/capture_inbound_lead.py": "e7dd07121d12ae2c548aade9f70e5cf4888fb2af"
};
const paths=["sales/offer.html","content_worker.py","supabase/functions/revenue-inbound/lead-intake.mjs","supabase/functions/revenue-inbound/index.ts","scripts/capture_inbound_lead.py"];
function stage(files,web){const prod="https://wuzmqruxdclstezitsbf.supabase.co",dry="https://cucvayuoqowkqxojkaem.supabase.co";if(!/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(web)||[prod,dry,"https://ai-revenue-agent-seven.vercel.app","https://apex-content-worker-production.up.railway.app"].includes(web))throw Error("invalid test origin");const out={...files};const replaceOnce=(s,a,b)=>{if(s.split(a).length!==2)throw Error("unexpected source shape");return s.replace(a,b)};out["sales/offer.html"]=replaceOnce(out["sales/offer.html"],`data-lead-endpoint="${prod}/functions/v1/revenue-inbound"`,`data-lead-endpoint="${dry}/functions/v1/revenue-inbound"`);out["content_worker.py"]=replaceOnce(out["content_worker.py"],`connect-src ${prod};`,`connect-src ${dry};`);let p="supabase/functions/revenue-inbound/lead-intake.mjs";out[p]=replaceOnce(out[p],`return origin === "https://ai-revenue-agent-seven.vercel.app"\n    || origin === "https://apex-content-worker-production.up.railway.app";`,`return origin === "${web}";`);p="supabase/functions/revenue-inbound/index.ts";out[p]=replaceOnce(out[p],`  const secretKey = getSecretKey();`,`  if (url !== "${dry}") return json({ accepted: false, errors: ["isolated_project_required"] }, 503, origin);\n  const secretKey = getSecretKey();`);// The offline Python fixture must never inherit a production SQLite mount or env override.
p="scripts/capture_inbound_lead.py";
out[p]=replaceOnce(out[p], "DB_PATH = os.getenv('REVENUE_DB_PATH', '/files/data/revenue_agent.db')", "DB_PATH = None");
out[p]=replaceOnce(out[p], "    if not args.no_persist:\n        record_intake(lead)", "    if not args.no_persist:\n        print(json.dumps({'accepted': False, 'errors': ['fixture_requires_no_persist']}))\n        raise SystemExit(2)");
out[p]=replaceOnce(out[p], "def record_intake(lead, path=DB_PATH):\n    directory", "def record_intake(lead, path=DB_PATH):\n    if path is None:\n        raise ValueError('explicit isolated test database required')\n    directory");
if(Object.values(out).some(s=>s.includes(prod)))throw Error("production API remains");return out;}
const [rootArg,outputArg,web]=process.argv.slice(2);
try {
  if(!rootArg||!outputArg||!web)throw Error("three explicit arguments required");
  const root=realpathSync(rootArg), output=resolve(outputArg);
  if(existsSync(output)||!existsSync(dirname(output)))throw Error("output must be a new directory under an existing parent");
  const actualOutput=join(realpathSync(dirname(output)),output.split(/[\\/]/).pop());
  const rel=relative(root,actualOutput);
  if(!rel||(!rel.startsWith(".."+"/")&&rel!==".."))throw Error("output must be outside pinned source");
  const files=Object.fromEntries(paths.map(p=>{
    const target=join(root,p);
    if(realpathSync(target)!==target)throw Error("source symlink or path alias: "+p);
    const bytes=readFileSync(target);
    const digest=createHash("sha1").update("blob "+bytes.length+"\0").update(bytes).digest("hex");
    if(digest!==sourcePins[p])throw Error("source blob mismatch: "+p);
    return [p,bytes.toString("utf8")];
  }));
  const out=stage(files,web);
  mkdirSync(actualOutput,{recursive:false});
  for(const p of paths){const target=join(actualOutput,p);mkdirSync(dirname(target),{recursive:true});writeFileSync(target,out[p],{flag:"wx"});}
  console.log(JSON.stringify({fixturePrepared:true,sourceBlobsVerified:true,hostedAcceptance:false,reviewerReceipt:false,warning:"Offline fixture only; do not deploy or execute worker."}));
} catch(e){console.error(String(e.message));process.exitCode=1;}
