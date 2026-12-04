# CRM webhook duplicate-contact diagnostic — review-only service

Prepared 2026-12-03. Synthetic demonstration only; not a claim of past client results. No connection to any customer CRM is authorized by this document.

## Proposed bounded service
Two-hour diagnostic at illustrative USD 60/hour (USD 120 cap), subject to buyer and owner approval. Deliver a redacted reproduction, root-cause classification, minimal patch plan, test matrix and rollback plan. If the approved sandbox permits a safe fix within the cap, validate it; otherwise stop at diagnosis. No production edit or customer-data export.

## Intake and evidence
Confirm CRM provider, unique-key rules, authorized test environment, retry behavior, concurrency settings, anonymized event IDs and correlation timestamps. Request the smallest relevant workflow export with tokens and PII removed. Do not request credentials in marketplace chat. Confirm AI-assisted work is permitted and no real customer data will be sent to an AI provider.

## Acceptance matrix
| Test | Expected result |
| --- | --- |
| New synthetic contact | One create |
| Same delivery retried | No second create |
| New delivery with same normalized email | Existing contact selected |
| Same event ID with different identity | Manual review |
| Missing or invalid email | Manual review, no create |
| Two concurrent deliveries | Atomic unique/upsert or reservation, one contact |
| Timeout after provider accepted create | Query/reconcile before retry; no blind second create |
| Provider rate-limit or transient failure | Bounded retry with backoff, no duplicate |
| Tenant A and B share an address | No cross-tenant contact merge |
| Existing duplicate records | Flag for authorized review, no deletion |

Run `node examples/crm_webhook_idempotency_demo.mjs` for the in-memory demonstration. Its ten assertions cover basic identity and replay paths; concurrency, provider timeouts, retries and tenant isolation require separate integration tests. Map is not a distributed lock. Email normalization must follow provider and tenant identity policy.

## Safe delivery
Capture before/after synthetic counts, exact changed workflow step, rollback export and remaining limitations. Record customer approval separately for any write. Avoid changing unrelated automations, consent flags, subscriptions, marketing messaging or live data. No paid tools, submissions, or external messages are authorized by this runbook.
