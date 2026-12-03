import assert from 'node:assert/strict';
import { reviewInvoiceAllocation } from './invoice-allocation.mjs';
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
 ["open row",inv,{...page,data:[{...row,status:"open"}]},"invoice_allocation_total_mismatch"],
 ["legacy invoice only",inv,{has_more:false,data:[]},"complete_invoice_payments_required"],
 ["unknown status",inv,{...page,data:[{...row,status:"unexpected"}]},"unknown_allocation_status"],
 ];
 for (const [name,i,p,expected] of cases) {const r=review(i,p);check(r.cashVerified===false && (r.state===expected||r.reason===expected),name);}
 return cases.length;
}
console.log(`Passed ${testReview(reviewInvoiceAllocation, (ok,name)=>assert.ok(ok,name))} synthetic cases`);
