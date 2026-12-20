#!/usr/bin/env python3
"""Bounded daily inherited-property research for the existing revenue worker.

This stage only evaluates explicitly supplied, private, authorized records.
No contacts, scraping, contracts, funds or external actions; no raw records in
the shared research ledger or stdout. An empty input is a safe, visible no-op.
"""
import json
import os
import re
import sqlite3
import stat
from collections import Counter
from datetime import datetime, timezone, date
from pathlib import Path
from urllib.parse import urlparse

try:
    from scripts.inherited_property_research import MODEL_ID, REQUIRED_CLEARANCE, evaluate, persist
except ModuleNotFoundError:
    from inherited_property_research import MODEL_ID, REQUIRED_CLEARANCE, evaluate, persist

MAX_BYTES = 256 * 1024
MAX_RECORDS = 100


def dated_https(ref, today, max_age):
    if not isinstance(ref, dict):
        return False
    try:
        url = urlparse(ref["source_url"])
        age = (today - date.fromisoformat(ref["source_date"])).days
        return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password and 0 <= age <= max_age
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def private_payload(filename):
    path = Path(filename)
    resolved = path.resolve(strict=True)
    root = Path(__file__).resolve().parents[1]
    if not path.is_absolute() or path != resolved or root in resolved.parents:
        raise ValueError("not an approved private path")
    # Use nonblocking open and disallow final-component symlinks even if the file
    # changes between resolution and open. Never read a FIFO or device.
    fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > MAX_BYTES):
            raise ValueError("not a bounded owner-private file")
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("input too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("expected object")
    return payload


def screen(payload, today):
    jurisdiction = payload.get("jurisdiction")
    if not isinstance(jurisdiction, str) or not re.fullmatch(r"US-[A-Z]{2}", jurisdiction):
        raise ValueError("explicit US state required")
    records = payload.get("records")
    if (not isinstance(records, list) or len(records) > MAX_RECORDS
            or any(not isinstance(r, dict) for r in records)):
        raise ValueError("invalid record batch")
    if payload.get("authorized_research_input") is not True:
        raise ValueError("input authorization missing")
    clearance = payload.get("jurisdiction_clearance")
    references = payload.get("clearance_references")
    if not isinstance(clearance, dict) or not isinstance(references, dict):
        clearance, references = {}, {}
    # Source links are not proof. Require a dated professional-review attestation
    # for each gate; the authorized operator must independently verify it.
    gates = {key: clearance.get(key) is True
             and dated_https(references.get(key), today, 30)
             and references[key].get("jurisdiction") == jurisdiction
             and references[key].get("professional_review_attested") is True
             for key in REQUIRED_CLEARANCE}
    normalized = []
    for record in records:
        # Reject stale or missing dated listing/authority evidence; never infer
        # probate authority from a name, relationship, ownership or equity.
        item = dict(record)
        if not dated_https(record, today, 30):
            item["source_url"] = None
        if not dated_https(record.get("seller_authority_evidence"), today, 30):
            item["seller_authority_verified"] = False
        if not dated_https(record.get("buyer_price_evidence"), today, 30):
            item["supported_buyer_price"] = None
        comps = record.get("closed_comps")
        item["closed_comps"] = [c for c in comps if isinstance(c, dict)
                                and dated_https({"source_url": c.get("source_url"),
                                                "source_date": c.get("closed_date")}, today, 180)] if isinstance(comps, list) else []
        normalized.append(item)
    result = evaluate({"jurisdiction": jurisdiction, "jurisdiction_clearance": gates,
                       "records": normalized, "source": "authorized_private_input"})
    reasons = Counter(reason for row in result["results"] for reason in row["reasons"])
    return {"model_id": MODEL_ID, "mode": "research_only", "jurisdiction": jurisdiction,
            "state": "reviewed" if all(gates.values()) else "jurisdiction_blocked",
            "evaluated": result["evaluated"], "qualified": result["qualified"],
            "reason_counts": dict(sorted(reasons.items())),
            "jurisdiction_cleared": all(gates.values()), "external_actions_allowed": False,
            "collected_revenue": 0.0}


def cycle(db_path, input_path=None, current=None):
    today = (current or datetime.now(timezone.utc)).date()
    day = today.isoformat()
    summary = {"model_id": MODEL_ID, "mode": "research_only", "jurisdiction": "unspecified",
               "state": "awaiting_authorized_property_data", "evaluated": 0, "qualified": 0,
               "external_actions_allowed": False, "collected_revenue": 0.0}
    if input_path:
        try:
            summary = screen(private_payload(input_path), today)
        except (OSError, ValueError, UnicodeError, RuntimeError, TypeError):
            summary["state"] = "input_invalid_or_unavailable"
    # Reuse the existing model/day/jurisdiction ledger. Preserve a completed
    # evaluation against later same-day empty runs; allow a blocked state to be
    # corrected once new authorized evidence is supplied.
    with sqlite3.connect(db_path, timeout=10) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_research_daily'").fetchone()
        if exists:
            row = db.execute("SELECT report_json FROM model_research_daily WHERE model_id=? AND run_day=? AND jurisdiction=?",
                             (MODEL_ID, day, summary["jurisdiction"])).fetchone()
            if row:
                previous = json.loads(row[0])
                if previous.get("state") == "reviewed" or previous == summary:
                    return {"state": "already_checked", "day_utc": day, "external_actions_allowed": False,
                            "collected_revenue": 0.0}
    persist(db_path, day, summary)
    return {**summary, "day_utc": day}


if __name__ == "__main__":
    print(json.dumps(cycle(os.getenv("REVENUE_DB_PATH", "/files/data/revenue_agent.db"),
                           os.getenv("APEX_INHERITED_PROPERTY_INPUT")), sort_keys=True))
