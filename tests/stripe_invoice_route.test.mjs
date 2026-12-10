import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { createHmac, webcrypto } from "node:crypto";
import { paidEvent } from "../supabase/functions/stripe-revenue/paid-event.mjs";
import { isApexRevenueEvent } from "../supabase/functions/stripe-revenue/apex-ownership.mjs";
import { readBoundedStripeBody } from "../supabase/functions/stripe-revenue/bounded-stripe-body.mjs";
import { resolveLeadId } from "../supabase/functions/stripe-revenue/lead-attribution.mjs";
import { recordInvoiceHold } from "../supabase/functions/stripe-revenue/invoice-hold.mjs";

const dir = new URL("../supabase/functions/stripe-revenue/", import.meta.url);
const source = readFileSync(new URL("index.ts",dir),"utf8");
// Execute the real handler with injected imports, removing only its known TS annotations.
// No live services, credentials or writes; this is a synthetic HTTP routing test.
const js = source.replace(/^import .*;\r?\n/gm,"")
  .replace("body: unknown","body").replaceAll(": string)",")")
  .replaceAll(": string,",",").replace("event: Record<string, any>","event")
  .replace("req: Request","req").replace("leadId: string | null","leadId");
const ownershipSource = readFileSync(new URL("apex-ownership.mjs",dir),"utf8");
const link = ownershipSource.match(/const APEX_SETUP_LINK_ID = '([^']+)'/)[1];
const meta={apex_property_id:"003",apex_offer:"ai_response_managed_monthly"};
const invoice={id:"evt_test_invoice",type:"invoice.paid",livemode:true,created:1796340000,data:{object:{id:"in_test",livemode:true,status:"paid",amount_paid:9900,currency:"usd",customer_email:"test@example.test",parent:{subscription_details:{metadata:meta,subscription:"sub_test"}}}}};

function harness(){
  const calls=[], holds=new Map(); let handler, failWrite=false, failRead=false;
  const db={from(table){
    calls.push(table);
    if(table==="stripe_invoice_reconciliation_holds") return {
      upsert:async(row,opts)=>{
        assert.equal(opts.ignoreDuplicates,true);assert.equal(opts.onConflict,"processor_event_id");
        if(failWrite)return {error:true};
        if(!holds.has(row.processor_event_id))holds.set(row.processor_event_id,{...row});
        return {error:null};
      },
      select:()=>({eq:(_key,id)=>({maybeSingle:async()=>failRead?{error:true}:{data:holds.get(id),error:null}})})
    };
    if(table==="inbound_leads")return {select:()=>({eq:()=>({eq:()=>({maybeSingle:async()=>({data:null,error:null})})})})};
    if(table==="verified_revenue_events")return {upsert:async()=>({error:null})};
    throw Error("unexpected table");
  }};
  const env={STRIPE_REVENUE_WEBHOOK_SECRET:"fixture-secret",SUPABASE_URL:"https://example.test",SUPABASE_SERVICE_ROLE_KEY:"fixture-key"};
  runInNewContext(js,{Deno:{env:{get:k=>env[k]},serve:fn=>handler=fn},Response,TextEncoder,TextDecoder,Uint8Array,crypto:webcrypto,createClient:()=>db,paidEvent,isApexRevenueEvent,readBoundedStripeBody,resolveLeadId,recordInvoiceHold});
  async function send(event,valid=true){
    const body=JSON.stringify(event), t=Math.floor(Date.now()/1000);
    const sig=createHmac("sha256",env.STRIPE_REVENUE_WEBHOOK_SECRET).update(t+"."+body).digest("hex");
    const response=await handler(new Request("https://example.test",{method:"POST",body,headers:{"stripe-signature":"t="+t+",v1="+(valid?sig:"0".repeat(64))}}));
    return {status:response.status,body:await response.json()};
  }
  return {calls,holds,send,failWrite:()=>failWrite=true,failRead:()=>failRead=true};
}

test("signed owned invoice only creates a reconciliation hold; replay remains one row",async()=>{
  const h=harness();
  for(let i=0;i<2;i++)assert.deepEqual(await h.send(invoice),{status:200,body:{received:true,reconciliation_required:true}});
  assert.equal(h.holds.size,1);
  assert.ok(h.calls.every(t=>t==="stripe_invoice_reconciliation_holds"));
  assert.equal(h.holds.get(invoice.id).reported_amount_minor,9900);
  assert.equal(JSON.stringify([...h.holds.values()]).includes("test@example.test"),false);
  const changed=structuredClone(invoice);changed.data.object.amount_paid=100;
  assert.equal((await h.send(changed)).status,500);
  assert.equal(h.holds.get(invoice.id).reported_amount_minor,9900);
});
test("hold write/read failures return retryable 500 without revenue writes",async()=>{
  for(const fail of ["failWrite","failRead"]){
    const h=harness();h[fail]();
    assert.deepEqual(await h.send(invoice),{status:500,body:{received:false,error:"invoice_hold_failed"}});
    assert.ok(h.calls.every(t=>t==="stripe_invoice_reconciliation_holds"));
  }
});
test("invalid signature, non-live and foreign events cannot create holds",async()=>{
  const h=harness();
  assert.equal((await h.send(invoice,false)).status,400);
  assert.equal((await h.send({...invoice,livemode:false})).body.reason,"non_live_event");
  const foreign=structuredClone(invoice);foreign.data.object.parent.subscription_details.metadata.apex_property_id="002";
  assert.equal((await h.send(foreign)).body.reason,"not_apex_property");
  assert.equal(h.calls.length,0);
});
test("external payment and malformed amount are held, not treated as cash",async()=>{
  const h=harness();
  const external=structuredClone(invoice);external.data.object.paid_out_of_band=true;
  assert.equal((await h.send(external)).body.reconciliation_required,true);
  assert.equal(h.holds.get(invoice.id).reason,"external_payment_evidence_required");
  const bad=structuredClone(invoice);bad.id="evt_bad";delete bad.data.object.currency;
  assert.equal((await h.send(bad)).body.reconciliation_required,true);
  assert.equal(h.holds.get(bad.id).reported_currency,null);
  assert.ok(h.calls.every(t=>t==="stripe_invoice_reconciliation_holds"));
});
test("existing one-time paid checkout path remains separate",async()=>{
  const h=harness();
  const event={id:"evt_checkout",type:"checkout.session.completed",livemode:true,created:1796340000,data:{object:{id:"cs_test",mode:"payment",payment_status:"paid",payment_link:link,amount_total:10000,currency:"usd",customer_email:"test@example.test"}}};
  assert.deepEqual(await h.send(event),{status:200,body:{received:true}});
  assert.deepEqual(h.calls,["inbound_leads","verified_revenue_events"]);
  assert.equal(h.holds.size,0);
});
