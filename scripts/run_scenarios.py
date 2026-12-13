"""Run the acceptance scenarios end-to-end against the mock services (no server needed).

Usage:  python -m scripts.run_scenarios          (from repo root)
Writes a fresh runtime/ state and prints a PASS/FAIL table.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RETRY_BASE_DELAY_S", "0.05")

from app import config  # noqa: E402
from app.audit_log import read_logs  # noqa: E402
from app.connectors import email_outbox, reset_demo_state  # noqa: E402
from app.graph import resume_run, start_run  # noqa: E402


def ev(name: str) -> dict:
    return json.loads((config.EVENTS_DIR / f"{name}.json").read_text())


def main() -> int:
    reset_demo_state()
    results = []

    def check(name, cond, detail):
        results.append((name, bool(cond), detail))

    # 1. Normal event -> drafts -> human approval -> mock outbox
    normal = ev("01_normal")
    normal["use_llm"] = os.getenv("SCENARIO_USE_LLM", "0") == "1"
    r = start_run(normal)
    cats = {d["submission_id"]: d["category"] for d in r["decisions"]}
    check("normal: pauses for approval", r["status"] == "awaiting_approval", r["status"])
    check("normal: finds pending + drafts", sorted(d["submission_id"] for d in r["drafts"]) == ["S-1001", "S-1003", "S-1004"],
          f"drafts={[d['submission_id'] for d in r['drafts']]} cats={cats}")
    check("normal: nothing sent before approval", len(email_outbox.all()) == 0, f"outbox={len(email_outbox.all())}")
    decisions = {d["draft_id"]: {"action": "approve" if d["submission_id"] != "S-1003" else "reject"} for d in r["drafts"]}
    r2 = resume_run(r["run_id"], {"reviewer": "Scenario Reviewer", "decisions": decisions})
    check("normal: only approved go to mock outbox", r2["summary"]["sent_to_mock_outbox"] == 2, r2["summary"])

    # 2. Repeated event (same event_id) -> ignored
    r3 = start_run(ev("01_normal"))
    check("repeat: duplicate ignored", r3["status"] == "duplicate", r3["summary"])

    # 3. Invalid event -> rejected, no fetch
    r4 = start_run(ev("02_invalid"))
    check("invalid: rejected with reasons", r4["status"] == "rejected" and len(r4["errors"]) >= 4, r4["errors"])
    malformed = start_run("{not json")
    check("invalid: non-object rejected", malformed["status"] == "rejected", malformed["errors"])

    # 4. Outage -> 3 bounded retries -> failure branch, logged
    r5 = start_run(ev("03_failure_outage"))
    errs = [x for x in read_logs(run_id=r5["run_id"]) if x["level"] == "ERROR"]
    check("outage: fails after bounded retries", r5["status"] == "failed" and r5["summary"]["attempts"] == config.CONNECTOR_MAX_ATTEMPTS,
          r5["summary"])
    check("outage: failure logged", len(errs) == config.CONNECTOR_MAX_ATTEMPTS + 1, f"{len(errs)} ERROR log lines")

    # 5. Recovery: failed event_id may be retried once upstream recovers
    retry = ev("03_failure_outage")
    retry["simulate_failure"] = None
    r6 = start_run(retry)
    check("recovery: failed event re-sent succeeds", r6["status"] in ("awaiting_approval", "no_action"), r6["status"])

    # 6. Transient failure -> recovers on retry within the same run
    r7 = start_run(ev("04_failure_transient"))
    fetch_ok = [x for x in read_logs(run_id=r7["run_id"]) if x["node"] == "fetch_submissions" and x["level"] == "INFO"]
    check("transient: recovered on retry", r7["status"] == "awaiting_approval" and fetch_ok
          and fetch_ok[0]["data"]["recovered"], f"status={r7['status']} attempt={fetch_ok[0]['data']['attempt'] if fetch_ok else None}")

    # 7. Already-reminded students are not re-drafted by a *new* event
    check("repeat: reminded students skipped by new event", not any(d["submission_id"] in ("S-1001", "S-1004") for d in r6["drafts"]),
          [d["submission_id"] for d in r6["drafts"]])

    # 8. No real external action, secrets redacted
    outbox = email_outbox.all()
    check("no real external action", all(m["delivery"].startswith("SIMULATED") for m in outbox), f"{len(outbox)} simulated")
    log_text = config.LOG_FILE.read_text()
    check("logs: emails masked", "aarav.sharma@" not in log_text, "a***@... masking")
    if config.LLM_API_KEY:
        check("logs: api key redacted", config.LLM_API_KEY not in log_text, "key absent")

    width = max(len(n) for n, _, _ in results)
    ok = all(p for _, p, _ in results)
    for name, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {name.ljust(width)}  {str(detail)[:110]}")
    print(f"\n{sum(p for _, p, _ in results)}/{len(results)} checks passed. Log: {config.LOG_FILE}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
