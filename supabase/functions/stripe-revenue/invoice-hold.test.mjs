import { buildInvoiceHold, recordInvoiceHold } from "./invoice-hold.mjs";

async function testInvoiceHold(build,record) {
  const hash="a".repeat(64), meta={apex_property_id:"003",apex_offer:"ai_response_managed_monthly"};
  const event={id:"evt_fixture",type:"invoice.paid",livemode:true,data:{object:{id:"in_fixture",livemode:true,status:"paid",amount_paid:9900,currency:"usd",customer_email:"fictional@example.test",parent:{subscription_details:{metadata:meta}}}}};
  let n=0;
  const check=(ok,name)=>{if(!ok)throw Error(name);n++;};
  const altered=o=>({...event,data:{object:{...event.data.object,...o}}});
  const row=build(event,hash);
  check(row.reported_amount_minor===9900 && row.reason==="independent_processor_reconciliation_required","normal hold");
  check(!JSON.stringify(row).includes("fictional")&&Object.keys(row).length===8,"no email/raw payload");
  check(build(altered({paid_out_of_band:true}),hash).reason==="external_payment_evidence_required","external");
  check(build(altered({amount_paid:0}),hash).reason==="invalid_invoice_amount_currency","zero");
  check(build(altered({amount_paid:9007199254740992}),hash).reported_amount_minor===null,"unsafe amount");
  check(build(altered({amount_paid:"9900"}),hash).reported_amount_minor===null,"string amount");
  check(build(altered({currency:undefined}),hash).reported_currency===null,"no default currency");
  check(build(altered({currency:"USD"}),hash).reported_currency===null,"invalid currency");
  check(build(altered({status:"open"}),hash).reason==="invalid_invoice_amount_currency","not paid");
  for(const [e,h] of [[{...event,id:""},hash],[altered({id:"cs_wrong"}),hash],[event,"bad"],[{...event,livemode:false},hash],[altered({parent:{subscription_details:{metadata:{apex_property_id:"002",apex_offer:meta.apex_offer}}}}),hash]]) {
    let rejected=false;try{build(e,h)}catch{rejected=true}check(rejected,"invalid or foreign event rejected");
  }
  let persisted=null, failWrite=false, failRead=false, count=0;
  const db={from(name){if(name!=="stripe_invoice_reconciliation_holds")throw Error("wrong table");return {upsert:async (r,opts)=>{if(opts.onConflict!=="processor_event_id"||opts.ignoreDuplicates!==true)throw Error("wrong dedup");if(failWrite)return {error:true};if(!persisted){persisted={...r};count++}return {error:null}},select:()=>({eq:()=>({maybeSingle:async()=>failRead?{error:true}:{data:persisted,error:null}})})}}};
  const first=await record(db,event,hash);
  check(first.cashVerified===false&&first.fulfillmentAuthorized===false&&first.state==="reconciliation_required","not cash or work");
  await record(db,event,hash);check(count===1,"duplicate replay");
  for(const mode of ["different_hash","write_error","read_error"]){failWrite=mode==="write_error";failRead=mode==="read_error";let rejected=false;try{await record(db,event,mode==="different_hash"?"b".repeat(64):hash)}catch{rejected=true}check(rejected,mode)}
  return n;
}

console.log("Passed " + await testInvoiceHold(buildInvoiceHold, recordInvoiceHold) + " synthetic assertions");
