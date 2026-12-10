import { createClient } from "npm:@supabase/supabase-js@2.111.0";
import { paidEvent } from "./paid-event.mjs";
import { recordInvoiceHold } from "./invoice-hold.mjs";
import { isApexRevenueEvent } from "./apex-ownership.mjs";
import { readBoundedStripeBody } from "./bounded-stripe-body.mjs";
import { resolveLeadId } from "./lead-attribution.mjs";

const PROPERTY_ID = "003";
const MAX_BODY_BYTES = 256 * 1024;
const SIGNATURE_TOLERANCE_SECONDS = 300;

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

function secretKey() {
  const raw = Deno.env.get("SUPABASE_SECRET_KEYS");
  return raw ? JSON.parse(raw)?.default : Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
}

function parseStripeSignature(value: string) {
  const fields = value.split(",").map((field) => field.split("=", 2));
  return {
    timestamp: Number(fields.find(([key]) => key === "t")?.[1] ?? 0),
    signatures: fields.filter(([key]) => key === "v1").map(([, signature]) => signature),
  };
}

function constantTimeEqual(left: string, right: string) {
  if (left.length !== right.length) return false;
  let mismatch = 0;
  for (let index = 0; index < left.length; index++) mismatch |= left.charCodeAt(index) ^ right.charCodeAt(index);
  return mismatch === 0;
}

async function hmacHex(secret: string, payload: string) {
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", key, encoder.encode(payload));
  return [...new Uint8Array(signature)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function verifyStripeSignature(body: string, header: string, secret: string) {
  const { timestamp, signatures } = parseStripeSignature(header);
  if (!timestamp || !signatures.length) return false;
  if (Math.abs(Math.floor(Date.now() / 1000) - timestamp) > SIGNATURE_TOLERANCE_SECONDS) return false;
  const expected = await hmacHex(secret, `${timestamp}.${body}`);
  return signatures.some((signature) => constantTimeEqual(signature, expected));
}

async function sha256(value: string) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return json({ received: false, error: "method_not_allowed" }, 405);
  // Cap the actual incoming stream, including unsigned chunked requests.
  const bounded = await readBoundedStripeBody(req, MAX_BODY_BYTES);
  if (!bounded.ok) return json({ received: false, error: bounded.error }, bounded.status);

  const webhookSecret = Deno.env.get("STRIPE_REVENUE_WEBHOOK_SECRET") ?? "";
  const url = Deno.env.get("SUPABASE_URL") ?? "";
  const key = secretKey() ?? "";
  if (!webhookSecret || !url || !key) return json({ received: false, error: "service_not_configured" }, 503);

  const body = bounded.text;
  const signature = req.headers.get("stripe-signature") ?? "";
  if (!(await verifyStripeSignature(body, signature, webhookSecret))) {
    return json({ received: false, error: "invalid_signature" }, 400);
  }

  let event: Record<string, any>;
  try {
    event = JSON.parse(body);
  } catch {
    return json({ received: false, error: "invalid_json" }, 400);
  }

  if (event.livemode !== true) {
    return json({ received: true, ignored: true, reason: "non_live_event" });
  }

  // This Stripe account serves multiple apps. Never record foreign or unknown
  // payments as APEX property 003 revenue, even when Stripe signs the event.
  if (!isApexRevenueEvent(event)) {
    return json({ received: true, ignored: true, reason: "not_apex_property" });
  }

  // An invoice notification is not independent proof of processor cash.
  // Persist a replay-safe hold before acknowledging it; never trigger fulfillment here.
  if (event.type === "invoice.paid") {
    try {
      const db = createClient(url, key, { auth: { persistSession: false } });
      await recordInvoiceHold(db, event, await sha256(body));
    } catch {
      return json({ received: false, error: "invoice_hold_failed" }, 500);
    }
    return json({ received: true, reconciliation_required: true });
  }

  const payment = paidEvent(event);
  if (!payment) return json({ received: true, ignored: true });
  if (!Number.isInteger(payment.amount) || payment.amount <= 0) {
    return json({ received: false, error: "invalid_paid_amount" }, 422);
  }

  const supabase = createClient(url, key, { auth: { persistSession: false } });
  const emailHash = payment.email ? await sha256(payment.email) : null;
  let leadId: string | null = null;
  try {
    leadId = await resolveLeadId(supabase, PROPERTY_ID, emailHash);
  } catch {
    return json({ received: false, error: "lead_lookup_failed" }, 500);
  }

  const { error } = await supabase.from("verified_revenue_events").upsert({
    processor_event_id: String(event.id),
    source_object_id: payment.sourceObjectId,
    property_id: PROPERTY_ID,
    lead_id: leadId,
    processor: "stripe",
    event_type: String(event.type),
    payment_reference: payment.paymentReference,
    revenue_kind: payment.kind,
    amount_cents: payment.amount,
    currency: payment.currency,
    customer_email_hash: emailHash,
    occurred_at: new Date(Number(event.created ?? 0) * 1000).toISOString(),
  }, { onConflict: "processor,property_id,source_object_id", ignoreDuplicates: true });

  if (error) return json({ received: false, error: "database_error" }, 500);
  return json({ received: true });
});
