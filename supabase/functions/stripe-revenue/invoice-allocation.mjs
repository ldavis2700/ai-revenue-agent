/** Candidate-only invoice allocation inspection. Never grants delivery or cash credit. */
export function reviewInvoiceAllocation(invoice, page) {
  // Pure shape check; caller must retrieve every page from the authenticated
  // processor and independently reconcile charges, refunds, disputes and payouts.
  const hold = reason => ({ state: "reconciliation_required", reason, cashVerified: false });
  const validId = (v, prefix) => typeof v === "string" && v.startsWith(prefix) && /^[A-Za-z0-9_]+$/.test(v) && v.length > prefix.length && v.length <= 128;
  if (!invoice || invoice.livemode !== true || !validId(invoice.id, "in_") || invoice.status !== "paid") return hold("invoice_not_live_paid");
  if (invoice.paid_out_of_band === true) return hold("external_payment_evidence_required");
  if (!Number.isSafeInteger(invoice.amount_paid) || invoice.amount_paid <= 0 || !/^[a-z]{3}$/.test(invoice.currency ?? "")) return hold("invalid_invoice_amount_currency");
  if (!page || page.has_more !== false || !Array.isArray(page.data) || page.data.length === 0) return hold("complete_invoice_payments_required");
  const seen = new Set(), intents = new Set(), allocations = [];
  let total = 0;
  for (const row of page.data) {
    if (!row || row.object !== "invoice_payment" || !validId(row.id,"inpay_") || seen.has(row.id) || row.invoice !== invoice.id || row.livemode !== true || row.currency !== invoice.currency) return hold("invalid_or_duplicate_allocation");
    seen.add(row.id);
    if (row.status === "open" || row.status === "canceled") {
      if (row.amount_paid !== null && row.amount_paid !== 0) return hold("inconsistent_unpaid_allocation");
      continue;
    }
    if (row.status !== "paid") return hold("unknown_allocation_status");
    const intent = row.payment?.payment_intent;
    if (row.payment?.type !== "payment_intent" || !validId(intent,"pi_")) return hold("unsupported_payment_source");
    if (intents.has(intent)) return hold("shared_intent_requires_reconciliation");
    if (!Number.isSafeInteger(row.amount_paid) || row.amount_paid <= 0 || !Number.isSafeInteger(total + row.amount_paid)) return hold("invalid_allocation_amount");
    intents.add(intent);
    total += row.amount_paid;
    allocations.push({ invoicePaymentId: row.id, paymentIntentId: intent, allocatedMinorUnits: row.amount_paid });
  }
  if (total !== invoice.amount_paid) return hold("invoice_allocation_total_mismatch");
  return {state:"allocation_candidate",reason:"independent_processor_reconciliation_required",currency:invoice.currency,allocations,cashVerified:false};
}

export async function collectInvoicePaymentPages(invoiceId, readPage) {
  // The injected reader must use authenticated, account-scoped GET /v1/invoice_payments,
  // fixed API version and bounded request timeout. No embedded lists or caller-supplied URLs.
  // Completion is list traversal only: not a consistent snapshot or proof of money movement.
  const hold = reason => ({state:"reconciliation_required",reason,cashVerified:false});
  const validId=(v,prefix)=>typeof v==="string" && v.length<=128 && v.length>prefix.length && v.startsWith(prefix) && /^[A-Za-z0-9_]+$/.test(v);
  if (!validId(invoiceId,"in_") || typeof readPage!=="function") return hold("invalid_pagination_request");
  const rows=[],seen=new Set();
  let cursor;
  for(let n=0;n<10;n++){
    const params={invoice:invoiceId,limit:100,...(cursor?{starting_after:cursor}:{})};
    let page;
    try {page=await readPage(params);} catch {return hold("invoice_payment_page_unavailable");}
    if(page?.object!=="list" || page.url!=="/v1/invoice_payments" || typeof page.has_more!=="boolean" || !Array.isArray(page.data) || page.data.length>100 || (page.has_more && !page.data.length)) return hold("invalid_invoice_payment_page");
    for(const row of page.data){
      if(row?.object!=="invoice_payment" || !validId(row.id,"inpay_") || row.invoice!==invoiceId || row.livemode!==true || seen.has(row.id)) return hold("invalid_or_duplicate_payment_page_row");
      seen.add(row.id);
      rows.push(row);
    }
    if(!page.has_more) return {state:"pagination_candidate",page:{has_more:false,data:rows},cashVerified:false};
    cursor=page.data[page.data.length-1].id;
  }
  return hold("invoice_payment_page_limit_exceeded");
}
