#!/usr/bin/env python3
"""Private, evidence-gated assumable mortgage and assignment research; no execution."""
import json
import math
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

try:
    from scripts.inherited_property_cycle import dated_https, private_payload, MAX_RECORDS
except ModuleNotFoundError:
    from inherited_property_cycle import dated_https, private_payload, MAX_RECORDS

MODEL_ID = "assumable_mortgage_research"
GATES = ("licensing", "assignment_disclosures", "lender_assumption",
         "privacy_and_data_access", "title_and_closing")
FINANCIAL = ("purchase_price", "principal_balance", "annual_rate_percent",
             "remaining_months", "taxes_monthly", "insurance_monthly", "hoa_monthly",
             "other_monthly", "closing_costs", "assumption_fees", "repairs_reserve",
             "other_liabilities", "verified_credits", "verified_cash_budget",
             "supported_buyer_price", "holding_legal_costs", "buyer_margin",
             "risk_reserve")


def number(value):
    return type(value) in (int, float) and 0 <= value <= 1e9 and math.isfinite(value)


def verified(ref, today, age=30):
    return dated_https(ref, today, age) and ref.get("verified_by_authorized_operator") is True


def assess(record, gates, today):
    reasons = []
    if not all(gates.values()):
        reasons.append("jurisdiction_not_cleared")
    key = record.get("parcel_id")
    if not isinstance(key, str) or not key.strip() or len(key) > 256:
        reasons.append("missing_property_identifier")
    if not (verified(record.get("listing_evidence"), today)
            and record.get("source_access_authorized") is True):
        reasons.append("listing_or_data_permission_unverified")
    if record.get("loan_type") not in ("FHA", "VA"):
        reasons.append("unsupported_loan_type")
    if not verified(record.get("servicer_approval_evidence"), today):
        reasons.append("servicer_approval_unverified")
    if not verified(record.get("loan_terms_evidence"), today):
        reasons.append("loan_terms_unverified")
    if not verified(record.get("seller_release_evidence"), today):
        reasons.append("seller_release_unverified")
    if record.get("loan_type") == "VA" and not verified(record.get("va_entitlement_evidence"), today):
        reasons.append("va_entitlement_unverified")
    if not verified(record.get("title_and_assignment_evidence"), today):
        reasons.append("title_or_assignment_unverified")
    if not verified(record.get("buyer_evidence"), today):
        reasons.append("buyer_unverified")
    if not verified(record.get("buyer_price_evidence"), today):
        reasons.append("buyer_price_unverified")
    if not verified(record.get("cash_budget_evidence"), today):
        reasons.append("cash_budget_unverified")
    if record.get("verified_credits") and not verified(record.get("credits_evidence"), today):
        reasons.append("credits_unverified")
    comps = record.get("closed_comps")
    if not isinstance(comps, list) or not 2 <= len(comps) <= 20 or any(
            not verified(c, today, 180) or not number(c.get("sold_price")) or c["sold_price"] <= 0
            or not isinstance(c.get("comp_id"), str) or not c["comp_id"]
            for c in comps):
        reasons.append("closed_comps_unverified")
    elif len({c["comp_id"] for c in comps}) != len(comps):
        reasons.append("duplicate_comps")
    elif number(record.get("supported_buyer_price")) and record["supported_buyer_price"] > max(c["sold_price"] for c in comps):
        reasons.append("unsupported_buyer_price")
    if not all(number(record.get(k)) for k in FINANCIAL):
        reasons.append("financial_inputs_missing_or_invalid")
        return reasons, None
    r = record
    if (r["purchase_price"] <= 0 or r["principal_balance"] <= 0
            or r["principal_balance"] > r["purchase_price"]
            or not 0 < r["annual_rate_percent"] <= 30
            or type(r["remaining_months"]) is not int or not 1 <= r["remaining_months"] <= 480):
        reasons.append("invalid_loan_economics")
        return reasons, None
    equity = r["purchase_price"] - r["principal_balance"]
    cash = equity + r["closing_costs"] + r["assumption_fees"] + r["repairs_reserve"] + r["other_liabilities"] - r["verified_credits"]
    if cash < 0:
        reasons.append("excess_credits_or_inconsistent_cash")
    if cash > r["verified_cash_budget"]:
        reasons.append("cash_requirement_exceeds_budget")
    rate = r["annual_rate_percent"] / 1200
    # Numerically stable amortization, including tiny positive rates.
    divisor = -math.expm1(-r["remaining_months"] * math.log1p(rate))
    monthly = r["principal_balance"] * rate / divisor if divisor else r["principal_balance"] / r["remaining_months"]
    monthly += sum(r[k] for k in ("taxes_monthly", "insurance_monthly", "hoa_monthly", "other_monthly"))
    spread = r["supported_buyer_price"] - r["purchase_price"] - sum(r[k] for k in (
        "closing_costs", "assumption_fees", "repairs_reserve", "other_liabilities",
        "holding_legal_costs", "buyer_margin", "risk_reserve"))
    if spread <= 0:
        reasons.append("nonpositive_conservative_spread")
    return reasons, {"cash_required": round(cash, 2), "monthly_all_in": round(monthly, 2),
                     "potential_pre_tax_spread": round(spread, 2)}


def screen(payload, today):
    jurisdiction = payload.get("jurisdiction")
    records = payload.get("records")
    if (not isinstance(jurisdiction, str) or not re.fullmatch(r"US-[A-Z]{2}", jurisdiction)
            or payload.get("authorized_research_input") is not True
            or not isinstance(records, list) or len(records) > MAX_RECORDS
            or any(not isinstance(r, dict) for r in records)):
        raise ValueError("invalid or unauthorized research batch")
    clearance = payload.get("jurisdiction_clearance")
    refs = payload.get("clearance_references")
    if not isinstance(clearance, dict) or not isinstance(refs, dict):
        clearance, refs = {}, {}
    gates = {key: clearance.get(key) is True
             and dated_https(refs.get(key), today, 30)
             and refs[key].get("jurisdiction") == jurisdiction
             and refs[key].get("professional_review_attested") is True for key in GATES}
    reasons = Counter()
    seen = set()
    qualified = 0
    for record in records:
        parcel = record.get("parcel_id")
        if isinstance(parcel, str):
            parcel = parcel.strip().upper()
            if parcel and parcel in seen:
                reasons["duplicate_property"] += 1
                continue
            if parcel:
                seen.add(parcel)
        flags, _ = assess(record, gates, today)
        reasons.update(flags)
        qualified += not flags
    # Only aggregated counts leave the private input or enter the shared ledger.
    return {"model_id": MODEL_ID, "mode": "research_only", "jurisdiction": jurisdiction,
            "state": "reviewed" if all(gates.values()) else "jurisdiction_blocked",
            "evaluated": len(records), "qualified": qualified,
            "reason_counts": dict(sorted(reasons.items())),
            "external_actions_allowed": False, "collected_revenue": 0.0}


def cycle(db_path, input_path=None, current=None):
    today = (current or datetime.now(timezone.utc)).date()
    result = {"model_id": MODEL_ID, "mode": "research_only", "jurisdiction": "unspecified",
              "state": "awaiting_authorized_property_data", "evaluated": 0,
              "qualified": 0, "external_actions_allowed": False, "collected_revenue": 0.0}
    if input_path:
        try:
            result = screen(private_payload(input_path), today)
        except (OSError, ValueError, UnicodeError, RuntimeError, TypeError):
            result["state"] = "input_invalid_or_unavailable"
    day = today.isoformat()
    payload = json.dumps(result, sort_keys=True)
    with sqlite3.connect(db_path, timeout=10) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS model_research_daily (
            model_id TEXT NOT NULL, run_day TEXT NOT NULL, jurisdiction TEXT NOT NULL,
            report_json TEXT NOT NULL, PRIMARY KEY(model_id, run_day, jurisdiction))""")
        db.execute("""INSERT INTO model_research_daily VALUES (?, ?, ?, ?)
            ON CONFLICT(model_id, run_day, jurisdiction) DO UPDATE SET report_json=excluded.report_json
            WHERE model_research_daily.report_json != excluded.report_json""",
                   (MODEL_ID, day, result["jurisdiction"], payload))
    return {**result, "day_utc": day}


if __name__ == "__main__":
    print(json.dumps(cycle(os.getenv("REVENUE_DB_PATH", "/files/data/revenue_agent.db"),
                           os.getenv("APEX_ASSUMABLE_MORTGAGE_INPUT")), sort_keys=True))
