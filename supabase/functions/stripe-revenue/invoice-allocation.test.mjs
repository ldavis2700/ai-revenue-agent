import assert from 'node:assert/strict';
import { reviewInvoiceAllocation, collectInvoicePaymentPages } from './invoice-allocation.mjs';
function testReview(review, check) {
 const inv={id:"in_fixture",livemode:true,status:"paid",amount_paid:9900,currency:"usd"};
 const row={object:"invoice_payment",id:"inpay_fixture",invoice:inv.id,livemode:true,status:"paid",currency:"usd",amount_paid:9900,payment:{type:"payment_intent",payment_intent:"pi_fixture"}};
 const page={has_more:false,data:[row]};
 const cases=[
 ["single allocation",inv,page,"allocation_candidate"],
 ["out of band",{...inv,paid_out_of_band:true},page,"external_payment_evidence_required"],
 ["test invoice",{...inv,livemode:false},page,"invoice_not_live_paid"],
 ["missing list",inv,null,"complete_invoice_payments_required"],
 ["truncated list",inv,{...page,has_more:true},"complete_invoice_payments_required"],
 ["duplicate row",inv,{...page,data:[row,row]},"invalid_or_duplicate_allocation"],
 ["foreign invoice",inv,{...page,data:[{...row,invoice:"in_other"}]},"invalid_or_duplicate_allocation"],
 ["test payment",inv,{...page,data:[{...row,livemode:false}]},"invalid_or_duplicate_allocation"],
 ["other currency",inv,{...page,data:[{...row,currency:"eur"}]},"invalid_or_duplicate_allocation"],
 ["external record",inv,{...page,data:[{...row,payment:{type:"payment_record"}}]},"unsupported_payment_source"],
 ["partial allocation",inv,{...page,data:[{...row,amount_paid:5000}]},"invoice_allocation_total_mismatch"],
 ["shared intent",inv,{...page,data:[{...row,amount_paid:5000},{...row,id:"inpay_second",amount_paid:4900}]},"shared_intent_requires_reconciliation"],
 ["multiple distinct allocations",inv,{...page,data:[{...row,amount_paid:5000},{...row,id:"inpay_second",amount_paid:4900,payment:{type:"payment_intent",payment_intent:"pi_second"}}]},"allocation_candidate"],
 ["string amount",inv,{...page,data:[{...row,amount_paid:"9900"}]},"invalid_allocation_amount"],
 ["open row",inv,{...page,data:[{...row,status:"open",amount_paid:null}]},"invoice_allocation_total_mismatch"],
 ["legacy invoice only",inv,{has_more:false,data:[]},"complete_invoice_payments_required"],
 ["paid plus open null",inv,{...page,data:[row,{...row,id:"inpay_open",status:"open",amount_paid:null}]},"allocation_candidate"],
 ["paid plus canceled zero",inv,{...page,data:[row,{...row,id:"inpay_canceled",status:"canceled",amount_paid:0}]},"allocation_candidate"],
 ["positive open",inv,{...page,data:[row,{...row,id:"inpay_open",status:"open"}]},"inconsistent_unpaid_allocation"],
 ["positive canceled",inv,{...page,data:[row,{...row,id:"inpay_canceled",status:"canceled"}]},"inconsistent_unpaid_allocation"],
 ["missing unpaid amount",inv,{...page,data:[row,{...row,id:"inpay_open",status:"open",amount_paid:undefined}]},"inconsistent_unpaid_allocation"],
 ["string zero unpaid",inv,{...page,data:[row,{...row,id:"inpay_open",status:"open",amount_paid:"0"}]},"inconsistent_unpaid_allocation"],
 ["negative unpaid",inv,{...page,data:[row,{...row,id:"inpay_open",status:"open",amount_paid:-1}]},"inconsistent_unpaid_allocation"],
 ["overlong invoice",{...inv,id:"in_"+"a".repeat(126)},{...page,data:[{...row,invoice:"in_"+"a".repeat(126)}]},"invoice_not_live_paid"],
 ["overlong allocation",inv,{...page,data:[{...row,id:"inpay_"+"a".repeat(123)}]},"invalid_or_duplicate_allocation"],
 ["overlong intent",inv,{...page,data:[{...row,payment:{...row.payment,payment_intent:"pi_"+"a".repeat(126)}}]},"unsupported_payment_source"],
 ["unknown status",inv,{...page,data:[{...row,status:"unexpected"}]},"unknown_allocation_status"],
 ];
 for (const [name,i,p,expected] of cases) {const r=review(i,p);check(r.cashVerified===false && (r.state===expected||r.reason===expected),name);}
 return cases.length;
}
console.log(`Passed ${testReview(reviewInvoiceAllocation, (ok,name)=>assert.ok(ok,name))} synthetic cases`);

async function testPagination(collect,check){
  const inv="in_fixture";
  const row=id=>({object:"invoice_payment",id,invoice:inv,livemode:true});
  const page=(data,has_more=false)=>({object:"list",url:"/v1/invoice_payments",data,has_more});
  const a=row("inpay_a"),b=row("inpay_b");
  let n=0;
  const verify=(ok,label)=>{check(ok,label);n++};
  const calls=[];
  const good=await collect(inv,async params=>{calls.push(params);return calls.length===1?page([a],true):page([b]);});
  verify(good.state==="pagination_candidate"&&good.page.data.length===2&&good.cashVerified===false,"two pages");
  verify(calls.length===2&&calls[0].invoice===inv&&calls[0].limit===100&&!Object.hasOwn(calls[0],"starting_after")&&calls[1].invoice===inv&&calls[1].starting_after===a.id,"cursor and stable invoice filter");
  const bad=[
    ["duplicate", [page([a],true),page([a])],"invalid_or_duplicate_payment_page_row"],
    ["foreign", [page([{...a,invoice:"in_other"}])],"invalid_or_duplicate_payment_page_row"],
    ["test mode",[page([{...a,livemode:false}])],"invalid_or_duplicate_payment_page_row"],
    ["wrong endpoint",[{...page([a]),url:"https://example.test"}],"invalid_invoice_payment_page"],
    ["missing boolean",[{...page([a]),has_more:undefined}],"invalid_invoice_payment_page"],
    ["empty continuing",[page([],true)],"invalid_invoice_payment_page"],
    ["oversize",[page(Array.from({length:101},(_,i)=>row("inpay_"+i)))],"invalid_invoice_payment_page"],
    ["malformed id",[page([row("pi_wrong")])],"invalid_or_duplicate_payment_page_row"],
    ["partial fetch error",[page([a],true),null],"invoice_payment_page_unavailable"]
  ];
  for(const [label,pages,reason] of bad){
    let i=0;
    const r=await collect(inv,async()=>{const p=pages[i++];if(!p)throw Error("fixture error");return p;});
    verify(r.reason===reason&&r.cashVerified===false&&!Object.hasOwn(r,"page"),label);
  }
  let readCount=0;
  const capped=await collect(inv,async()=>page([row("inpay_"+(++readCount))],true));
  verify(capped.reason==="invoice_payment_page_limit_exceeded"&&readCount===10&&!Object.hasOwn(capped,"page"),"bounded pages");
  const invalid=await collect("cs_wrong",async()=>{throw Error("must not read")});
  verify(invalid.reason==="invalid_pagination_request","invalid invoice");
  const empty=await collect(inv,async()=>page([]));
  verify(empty.state==="pagination_candidate"&&empty.page.data.length===0&&empty.cashVerified===false,"empty list is not cash");
  return n;
}
console.log(`Passed ${await testPagination(collectInvoicePaymentPages, (ok,label)=>assert.ok(ok,label))} synthetic pagination assertions`);
