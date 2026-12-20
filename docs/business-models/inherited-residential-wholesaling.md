# APEX Business Model: Inherited / Absentee-Owned Residential Property Wholesaling

Status: **research-only candidate** pending jurisdiction verification and implementation/deployment of the daily runner. Source: owner-supplied 68.8-second Instagram screen recording, https://www.instagram.com/reel/DfdL1E7RCx0/ (2026-11-13); GitHub issue #279. This is a separate lane from the vacant-land model (issue #213) and should share the existing business-model evidence ledger. Do not start another independent automation or ledger.

## What the video actually demonstrates

The reel advertises an unverified $56,000/month result and shows a Tranchi property screen including title/equity checks, “Get Cash Buyers,” “Flip This Contract,” and a purchase-and-sale agreement with earnest money. The creator illustrates four $14,000 assignments. It does **not** prove any transaction closed, the fees were paid, deal costs, a license exemption, permission to contact sellers, or authority to assign contracts. Treat claimed performance strictly as promotional, not as APEX revenue or a forecast.

## Practical business mechanism

Locate residential properties that may have motivated, **legally authorized** sellers; evaluate defensible after-repair/resale value and buyer demand; after professional legal review and the required owner approvals, seek an assignable purchase agreement or approved closing structure; qualify a buyer; close through a lawful title/escrow provider. Fees count as APEX revenue only when actually settled, attributed, and reconciled.

Neither inherited status nor absentee ownership alone indicates motivation, valid authority to sell, financial difficulty, or consent to be contacted. Do not exploit bereavement, infer death from unverified signals, or use invasive people searches.

## Daily, bounded autonomous research cycle

1. **Check gates first:** record the state/county, dated official legal sources, licensing and equitable-interest marketing requirements, assignment rules, probate executor/representative authority, title/escrow rules, fair housing, privacy, DNC/TCPA/CAN-SPAM. If unresolved, mark jurisdiction `blocked` and perform no seller/buyer outreach or offer activity.
2. **Collect permitted data:** only authorized public-record/data-provider feeds with documented rate/terms, at zero marginal cost by default. Track source URL/date, parcel ID, record owner and *verified* sale authority where available, legal description, assessor record, listing status, occupancy uncertainty, mortgage/equity uncertainty, taxes, liens, title flags, condition/repairs, recent **closed** comparable sales and buyer demand evidence. Never scrape behind access controls or purchase a paid subscription without approval.
3. **Validate and deduplicate:** block properties with uncertain estate authority, unverifiable owner identity, title defects, stale data, unsupported equity numbers, impossible price spreads, or insufficient comp evidence. Never auto-contact bereaved relatives.
4. **Underwrite conservatively:** calculate buyer-supported sale range, repair/holding expense, title/legal/inspection and closing costs, reserve for unknowns, buyer margin and potential *disclosed* assignment fee. Label all estimates with uncertainty and stop if conservative net is nonpositive.
5. **Research buyer demand:** consented investor lists and legitimate public buyer criteria only; distinguish a potential buyer from verified proof of funds and from completed purchases.
6. **Prepare nonbinding packets:** one sourced evidence packet per qualified lead with suitability score, caveats, compliance status, permitted next action and draft terms **for review**. Do not advertise a property or contractual interest that APEX lacks legal rights to market.
7. **Record the run:** append an idempotent date/model/jurisdiction-keyed result in the **existing** APEX model evidence system: sources, leads reviewed, rejected and why, qualified research packets, blockers, research cost/time, approvals pending and next safe action. Revenue defaults to $0 until independent settlement confirmation. Prioritize verified paid obligations over speculative leads; stop expensive/low-yield channels.

## Hard human, legal, and financial gates

No automatic outreach without jurisdiction-specific legal/consent review; no automated unsolicited phone/text/email campaigns; no seller exploitation or false ownership/buyer claims. Contracts, binding offers, signatures, escrow, earnest money, paid services, property acquisition, assignment, marketing an equitable interest, and closing require applicable licenses, lawful authority, suitable professional review, and deal-level approvals. APEX cannot substitute its own legal opinion.

## Acceptance checks before claiming 'runs daily'

- Code is integrated with existing APEX model portfolio runner with **idempotent** daily scheduling (no independent duplicate job).
- Unit tests: uncertain probate authority, purported inheritance without evidence, false equity, missing reliable closed comps, missing assignment/marketing rights, jurisdiction blocked, duplicates, unlawful outreach, negative net margin, and unverified paid fees.
- Demonstrate a successful dry run using synthetic leads and a source-linked lawful market research sample; show scheduling and logs from deployed worker.
- If deployment is pending or sources unavailable, report accurately **configured but not operating**, not autonomous earnings.

## Scale criteria

Promote only when jurisdiction gates are satisfied, reliable lawful inputs exist, buyers and transactions have independently verified evidence, and net settled revenue exceeds all variable and human operating costs. Compare opportunity cost against APEX's better-validated service clients. Do not buy access to the advertised platform without independent cost/benefit evidence.


## Standalone worker integration candidate — December 20, 2026

The new recording shows Tranchi's comparable-sales/contract/cash-buyer tools and
a $100,000 minus $40,000 gross spread illustration; neither that spread nor the
advertised monthly income is settled profit. Tranchi's own [terms](https://tranchi.ai/terms-of-services)
disclaim income guarantees. For the Ohio example, [ORC §5301.95](https://codes.ohio.gov/ohio-revised-code/section-5301.95)
requires a separate signed written disclosure before a wholesaler/grantee enters
a binding residential purchase contract, effective March 2, 2026. This does not
establish a license exemption, estate authority, or clearance for any specific deal.

The existing continuous worker calls the research-only stage after authorized
inbound, portfolio planning and general research; it uses the existing
`model_research_daily` ledger, one record per model/day/jurisdiction, with no
new service or spend. Repeated unchanged cycles are idempotent. Missing inputs
record a safe no-op; a valid same-day input may replace a blocked result.
After successful review, the worker does not overwrite that day's state.

Optional `APEX_INHERITED_PROPERTY_INPUT` points to an explicitly approved,
owner-private regular JSON file outside the source tree (0600, max 256 KiB,
100 records); the default is no input. Data must have an explicit US-state
jurisdiction, an authorization attestation, per-gate jurisdiction-matched dated
professional review references and fresh listing, sale authority, closed-sale
and buyer-price references. Attestations and links still require independent
verification; they are not legal opinions. Only counts and blocker categories,
not property/person identifiers or source URLs, enter the worker ledger/logs.
Use permitted feeds and do not harvest personal contact information. The stage
never performs outbound actions, creates deals, or counts estimated fees as
revenue. Identify a lawful feed and verify recurring deployed runs before
describing the standalone app as actively screening real opportunities.
