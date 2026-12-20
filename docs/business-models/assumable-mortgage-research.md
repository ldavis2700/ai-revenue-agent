# Assumable mortgage research — APEX #405

This is a research-only worker stage, not an acquisition, broker, loan
origination, marketing, or sales service. The social-media example promoted
a listing keyword and contract assignment strategy; it is not income evidence.
Never describe a home as free.

The existing worker evaluates an optional bounded, owner-private JSON file
named by APEX_ASSUMABLE_MORTGAGE_INPUT. No file means an explicit waiting state.
The schema is demonstrated in tests/test_assumable_mortgage_cycle.py using
fictional information. Use only voluntarily supplied or appropriately licensed,
dated property and servicer evidence; verify operator attestations independently.
The file must be absolute, outside the repository, owned by the worker user and
not group/world accessible. Do not commit actual property or credential data.
The stage persists anonymous aggregate counts under its own model ID in the
existing daily SQLite research ledger. It never contacts anyone or transacts.
It does not infer lender approval from listing text, a contract assignment,
or a low interest rate. The catalog estimates are conservative provisional
priors, not market results or forecasts, and remain outside low-risk execution
selection. Existing buyer obligations remain first.

Cash at close/reserves includes purchase price less verified assumable principal,
costs, fees, liabilities and reserve less independently verified credits.
Monthly principal and interest use the verified rate and remaining term; add
taxes, insurance, HOA and other known monthly costs. The conservative spread
subtracts acquisition and transaction costs, buyer margin and reserve from
supported buyer price. It is not a guaranteed assignment fee or collected cash.
No offers, outreach, contracts, financing, advertisements, commitments or
payments are made. Professional jurisdiction-specific review and lender
approval are required before any transaction, including assignment disclosures
and VA entitlement treatment. APEX does not provide legal or mortgage advice.

## Primary sources
- HUD FHA Single Family Housing Policy Handbook 4000.1:
  https://www.hud.gov/sites/default/files/OCHCO/documents/40001-hsgh-Update-17.pdf
- VA assumption guidance:
  https://www.benefits.va.gov/HOMELOANS/documents/circulars/26-23-10.pdf
- California DRE licensing statutes:
  https://www.dre.ca.gov/files/pdf/relaw/2026/relaw.pdf

## Verification
Run python -m unittest discover -s tests -p 'test_assumable_mortgage_cycle.py' -v.
No external service or spending required. Verify the deployed worker stage and
authorized data availability separately; a successful no-input cycle is not
lead discovery, revenue or commercial execution.
