# Business factory: paid-first SMB service offers (2026-12-08)

Status: candidate playbook only. No buyer, payment, deployment, subscription, or permission is implied. Reuse the existing opportunity_intake offer families, business_model_intelligence catalog, experiment_queue, mission_control and receipt-backed retention/reuse gates; do not create a second ledger or execution system.

## Stage and admission rules
1. Existing funded obligations and real buyer replies first. HAEVEN remains higher priority. Record canonical buyer/opportunity ID, source date, channel permissions, active hiring slots, requirements and duplicate status. No automated outreach, Connects, bids or contract acceptance without required approval.
2. Qualify buyer's baseline pain, exact acceptance test, evidence of willingness to pay, authorized systems/assets and human escalation owner. Listings are demand signals, not validated buyers or cash.
3. Before substantial work, require independently verified funding and permitted scope; record cost cap, actual available capacity, fee schedule, realistic work/support/revision time, refund exposure and direct costs. No fixed numeric experiment cap: admit only as evidence and capacity allow. Zero new spend unless transaction-specific approval.
4. Deliver only bounded, funded scope with sandbox/dummy data first; verify acceptance, reconcile settled revenue, fees, refunds, direct costs, actual labor, payout and bank receipt separately. No projected income as cash. Deduplicate by existing opportunity and payment identifiers.
5. Stop or re-scope on failed acceptance, negative contribution, missing permission, cost/usage breach or unsupported claims. Seek recurring support only with explicit buyer consent; scale after repeat paid demand, positive measured contribution and demonstrated capacity/retention; 50% contribution margin planning goal, $20,000/month collected gross conditional target. Preserve existing stop controls.

## Offer A: website inquiry-response pilot
Map to local_business_ai_package / lead_intake_qualification_routing_booking. Initial scope hypothesis: one existing inquiry form, one authorized destination, consent-aware acknowledgement, duplicate suppression, escalation and handover; no multi-page redesign in the pilot. Buyer supplies access, sandbox, approved messaging and routing. Acceptance: valid enquiry reaches correct destination once, malformed/duplicate/opt-out cases cannot trigger sends, urgent inquiries route to named human, retry/rollback works. Track actual response latency and accepted leads without promising conversion. Illustrative $300 pilot, 15% fees, $5 tool reserve and $30/h labor: 3h yields $160 contribution (53.3%); 4h yields $130 (43.3%). Full redesign at that price not validated.

## Offer B: inbound receptionist pilot
Same existing family, add voice only after authorized provider, funded usage, local privacy/disclosure and recording rules, verified number ownership, synthetic call tests and human fallback. One language, one inbound flow, FAQ and callback request, no outbound reactivation, emergency/medical advice, recording by default, or uncontrolled bookings. Confirm rate, usage cap, billing alerts/hard limit, escalation owner, retention, test transcripts and failure behavior before activation. No real phone number or paid account provisioned. Reuse offer A before voice if economics/capability uncertain.

Dec 8 provider evidence: https://vapi.ai/pricing (platform $0.05/min plus model/provider costs); https://www.retellai.com/pricing (advertised voice $0.07–$0.31/min, telephony and optional components may add costs); https://www.twilio.com/en-us/voice/pricing/us (US local inbound $0.0085/min and number $1.15/month). Confirm final provider configuration and all-in rates; never assume quoted ranges include every charge. Illustrative $300/month, 3% fee, $0.31/min scenario rate (not an all-in quote), $1.15 fixed, one hour support at $30, $20 reserve: 100 minutes contribution $208.85, 300 minutes $146.85, 1000 minutes -$70.15. Separate setup labor and acquisition cost not included in these monthly examples, so not measured margin. No unlimited plan.

## Dated demand screen
- https://www.upwork.com/jobs/~022130390718686156606 — Dec 8 $300 WordPress/n8n redesign, no hires at read, 50+ proposals on search, client reports $6478.52 historical total spend, 92% hire rate; scope exceeds narrow pilot and application costs 18 Connects. Conditional demand only.
- https://www.upwork.com/jobs/~022130087976096327948 — Dec 7 $400 Italian voice and WhatsApp automation, 50+ proposals, prior voice proof required, 11 Connects. Not presently qualified; no consented reactivation or voice proof.
- https://www.upwork.com/jobs/~022126449306418158816 — $700 broad multi-tenant receptionist SaaS, no verified previous hires, 50+ proposals, 15 Connects. Too broad for first pilot.
No buyer reply, bid or funding. First prioritize existing $750 research automation proposal on reply watch, then permissioned website intake pilot, then bounded funded UGC walkthrough or receptionist when evidence supports capacity. No speculative substantial build.

## Offline planning calculation
Integer cents, basis points, minute units; conservative round-up. Not payment code. 14 synthetic cases passed in isolated JS execution (website 3h/4h, voice 100/300/1000min, seven invalid inputs). Preserve as reusable planning reference, not deployed runtime.
```js
function assess(p){for(const k of ["price","feeBps","minutes","minuteCents","fixed","laborMinutes","laborHourly","reserve"])if(!Number.isSafeInteger(p[k])||p[k]<0||p[k]>1e8)throw Error(k);if(p.price===0||p.feeBps>10000)throw Error("terms");const cost=Math.ceil(p.price*p.feeBps/10000)+p.minutes*p.minuteCents+p.fixed+Math.ceil(p.laborMinutes*p.laborHourly/60)+p.reserve;return {cost,contribution:p.price-cost,meets50:2*cost<=p.price}}
```

Next: integrate compatible offer scope/cost fields into existing evidence model only after full source review and tests; reconcile stale fixed-cap language in APEX_WEALTH_EXECUTION.md with newer owner directive and existing APEX_RESEARCH_RUNTIME.md. Do not activate or deploy this document; no proof of new worker operation.
