-- Candidate only: preserve signed invoice notifications without creating revenue or work.
-- This table is not a cash ledger and has no fulfillment trigger.
create table public.stripe_invoice_reconciliation_holds (
  processor_event_id text primary key check (processor_event_id ~ '^evt_[A-Za-z0-9_]+$' and length(processor_event_id) <= 128),
  property_id text not null check (property_id = '003'),
  invoice_id text not null check (invoice_id ~ '^in_[A-Za-z0-9_]+$' and length(invoice_id) <= 128),
  event_type text not null check (event_type = 'invoice.paid'),
  reported_amount_minor bigint check (reported_amount_minor between 0 and 9007199254740991),
  reported_currency text check (reported_currency ~ '^[a-z]{3}$'),
  reason text not null check (reason in ('external_payment_evidence_required','invalid_invoice_amount_currency','independent_processor_reconciliation_required')),
  body_sha256 text not null check (body_sha256 ~ '^[0-9a-f]{64}$'),
  recorded_at timestamptz not null default now()
);
create index stripe_invoice_holds_invoice_idx on public.stripe_invoice_reconciliation_holds (invoice_id);
alter table public.stripe_invoice_reconciliation_holds enable row level security;
revoke all on public.stripe_invoice_reconciliation_holds from public, anon, authenticated, service_role;
grant select, insert on public.stripe_invoice_reconciliation_holds to service_role;
-- No UPDATE/DELETE grant: original observations are append-only to application roles.
-- A separate reviewed reconciliation process must independently establish payment
-- allocation, fees, disputes, refunds and settlement before any revenue or work write.
-- Do not apply this migration alone as evidence of that process or activate checkout.
