"""Local, private settlement intake. No external submissions or payment changes."""
import json
import os
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

def secure_url(value):
    u = urlsplit(value)
    return u.scheme == "https" and bool(u.hostname) and not u.username and not u.password

def classify(record, today):
    if date.fromisoformat(record["deadline"]) < today:
        return "expired"
    if not all(secure_url(record[k]) for k in ("notice_url", "claim_url")):
        return "source_review"
    # Input attestations are not independently verified evidence.
    return "eligibility_review"

def run(db, records, today):
    db.execute("""CREATE TABLE IF NOT EXISTS settlement_intake (
        case_id TEXT NOT NULL, claimant TEXT NOT NULL, deadline TEXT NOT NULL,
        notice_url TEXT NOT NULL, claim_url TEXT NOT NULL, status TEXT NOT NULL,
        PRIMARY KEY(case_id, claimant))""")
    for r in records:
        if r["claimant"] not in ("personal", "business"):
            raise ValueError("invalid claimant scope")
        if not r["case_id"].strip():
            raise ValueError("missing case identifier")
        state = classify(r, today)
        db.execute("""INSERT INTO settlement_intake VALUES (?,?,?,?,?,?)
            ON CONFLICT(case_id, claimant) DO UPDATE SET deadline=excluded.deadline,
            notice_url=excluded.notice_url,claim_url=excluded.claim_url,status=excluded.status""",
            (r["case_id"].strip().casefold(), r["claimant"], r["deadline"],
             r["notice_url"], r["claim_url"], state))
    return dict(db.execute("SELECT status, count(*) FROM settlement_intake GROUP BY status"))

def main():
    source = os.getenv("APEX_SETTLEMENT_INTAKE_PATH")
    if not source:
        print(json.dumps({"status":"blocked_private_source_configuration"}))
        return
    with Path(source).open() as f:
        records = json.load(f)
    if not isinstance(records, list) or len(records) > 1000:
        raise ValueError("invalid intake batch")
    with sqlite3.connect(os.environ["REVENUE_DB_PATH"], timeout=10) as db:
        print(json.dumps({"review_counts":run(db, records, date.today()),
                          "submission_enabled":False,"payment_verified":False}))
if __name__ == "__main__":
    main()
