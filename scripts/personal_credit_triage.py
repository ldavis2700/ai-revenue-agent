"""Local-only credit monitoring triage. No API keys, network calls, payments or disputes.

Input: a JSON object with account summaries the owner has explicitly authorized
for local processing. Never persist inputs or output personally identifying data.
This is decision support, not a score predictor or a debt-collection service.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path


def triage(report: dict) -> dict:
    """Return non-identifying review recommendations and approval gates."""
    if not isinstance(report, dict):
        raise ValueError("Expected JSON object")
    raw_date = report.get("report_date")
    try:
        report_date = date.fromisoformat(raw_date).isoformat()
    except (TypeError, ValueError):
        report_date = "unknown"
    findings = []
    for index, account in enumerate(report.get("accounts", [])):
        if not isinstance(account, dict):
            continue
        label = f"account_{index + 1}"  # intentionally omit creditor/account identity
        status = str(account.get("status") or "").lower()
        past_due = account.get("past_due_amount")
        if isinstance(past_due, (int, float)) and past_due > 0:
            findings.append({"item": label, "priority": "urgent",
                "action": "Verify the reported past-due amount and payment deadline with the creditor; arrange an affordable payment only with owner approval.",
                "reason": "reported_past_due"})
        balance, limit = account.get("balance"), account.get("credit_limit")
        if (isinstance(balance, (int, float)) and isinstance(limit, (int, float))
                and limit > 0 and "closed" not in status):
            ratio = balance / limit
            if ratio >= .30:
                findings.append({"item": label, "priority": "high",
                    "action": "Review individual revolving utilization and consider an affordable balance reduction after required obligations are covered; no automatic payment.",
                    "reason": "high_individual_utilization"})
        history = account.get("payment_statuses", [])
        historical_charge_off = (
            isinstance(history, list)
            and any(isinstance(entry, dict) and
                    re.search(r"\\bcharg(?:e|ed)[\\s_-]+off\\b",
                              str(entry.get("status") or ""), re.IGNORECASE)
                    for entry in history)
        )
        current_charge_off = bool(re.search(
            r"\\bcharg(?:e|ed)[\\s_-]+off\\b", status, re.IGNORECASE
        ))
        if current_charge_off or historical_charge_off or account.get("charge_off") is True:
            findings.append({"item": label, "priority": "review",
                "action": "Check charge-off reporting dates, ownership and balances against documentary evidence; dispute only verified inaccuracies with approval.",
                "reason": "charge_off_review"})
    collections = report.get("collections", [])
    if isinstance(collections, list) and collections:
        findings.append({"item": "collections", "priority": "review",
            "action": "Verify each collection's identity, balance, ownership and reporting dates with documentary evidence; do not assume a collection is inaccurate.",
            "reason": "collection_verification", "count": len(collections)})
    return {
        "report_date": report_date,
        "findings": findings,
        "requires_owner_approval": ["dispute_submission", "payment", "account_application",
                                    "creditor_contact", "data_transfer"],
        "limitations": ["No credit score forecasts or automatic account changes.",
                        "Only owner-supplied, authorized data is analyzed.",
                        "A bureau connection is NOT established by this module."]
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python personal_credit_triage.py /path/to/private-report.json", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(triage(data), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
