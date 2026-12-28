import { isApexRevenueEvent } from "./apex-ownership.mjs";

export function buildInvoiceHold(event, bodySha256) {
  // Caller must have verified the webhook signature on the exact original body.
  if (event?.type !== "invoice.paid" || !isApexRevenueEvent(event)) throw new Error("not_apex_invoice");
  const o = event.data.object;
  const validId = (v, prefix) => typeof v === "string" && v.length <= 128 && v.length > prefix.length && v.startsWith(prefix) && /^[A-Za-z0-9_]+$/.test(v);
  if (!validId(event.id,"evt_") || !validId(o.id,"in_") || typeof bodySha256 !== "string" || !/^[0-9a-f]{64}$/.test(bodySha256)) throw new Error("invalid_invoice_hold_identity");
  const amount = Number.isSafeInteger(o.amount_paid) && o.amount_paid >= 0 ? o.amount_paid : null;
  const currency = typeof o.currency === "string" && /^[a-z]{3}$/.test(o.currency) ? o.currency : null;
  const reason = o.paid_out_of_band === true ? "external_payment_evidence_required" :
    amount === null || amount === 0 || currency === null || o.status !== "paid" || o.livemode !== true ? "invalid_invoice_amount_currency" :
    "independent_processor_reconciliation_required";
  return {processor_event_id:event.id,property_id:"003",invoice_id:o.id,event_type:"invoice.paid",reported_amount_minor:amount,reported_currency:currency,reason,body_sha256:bodySha256};
}

export async function recordInvoiceHold(db, event, bodySha256) {
  const row=buildInvoiceHold(event,bodySha256);
  const table="stripe_invoice_reconciliation_holds";
  const columns=Object.keys(row).join(",");
  const inserted=await db.from(table).upsert(row,{onConflict:"processor_event_id",ignoreDuplicates:true});
  if (!inserted || inserted.error) throw new Error("invoice_hold_write_failed");
  const result=await db.from(table).select(columns).eq("processor_event_id",row.processor_event_id).maybeSingle();
  if (!result || result.error || !result.data || Object.keys(row).some(k=>result.data[k]!==row[k])) throw new Error("invoice_hold_readback_failed");
  return {state:"reconciliation_required",cashVerified:false,fulfillmentAuthorized:false};
}
