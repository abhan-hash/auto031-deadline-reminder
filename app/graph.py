"""LangGraph workflow: assessment deadline reminder.

trigger -> validate -> dedupe -> fetch (bounded retry loop) -> classify -> draft
        -> human approval (interrupt) -> mock dispatch -> finalize
Error branches: reject_event, skip_duplicate, handle_failure.
"""
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import config
from .audit_log import log
from .connectors import ConnectorError, email_outbox, processed_events, submissions_connector
from .drafting import draft_reminder

EVENT_FIELDS = {"event_id", "event_type", "triggered_by", "assessment_id", "as_of",
                "reminder_window_hours", "simulate_failure", "use_llm"}
TRIGGERS = {"manual", "schedule", "webhook", "file"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{3,64}$")


class State(TypedDict, total=False):
    run_id: str
    event: dict
    status: str
    errors: list[str]
    attempts: int
    submissions: list[dict]
    decisions: list[dict]
    drafts: list[dict]
    review: dict
    dispatched: list[dict]
    summary: dict


def _eid(s: State) -> str | None:
    ev = s.get("event") or {}
    return ev.get("event_id") if isinstance(ev, dict) else None


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


# ---------------------------------------------------------------- nodes
def receive_trigger(s: State) -> State:
    ev = s.get("event")
    log(s["run_id"], _eid(s), "receive_trigger", "INFO", "Trigger received",
        triggered_by=ev.get("triggered_by") if isinstance(ev, dict) else None, raw=ev)
    return {"status": "received", "errors": [], "attempts": 0}


def validate_event(s: State) -> State:
    ev, errs = s.get("event"), []
    if not isinstance(ev, dict):
        errs.append("event must be a JSON object")
    else:
        unknown = set(ev) - EVENT_FIELDS
        if unknown:
            errs.append(f"unknown fields: {sorted(unknown)}")
        if not isinstance(ev.get("event_id"), str) or not ID_RE.match(ev["event_id"]):
            errs.append("event_id must be 3-64 chars [A-Za-z0-9_-]")
        if ev.get("event_type") != "deadline_check":
            errs.append("event_type must be 'deadline_check'")
        if ev.get("triggered_by") not in TRIGGERS:
            errs.append(f"triggered_by must be one of {sorted(TRIGGERS)}")
        aid = ev.get("assessment_id")
        if not isinstance(aid, str) or not (aid == "*" or ID_RE.match(aid)):
            errs.append("assessment_id must be an id like 'AUTO-031' or '*'")
        if _parse_dt(ev.get("as_of")) is None:
            errs.append("as_of must be an ISO-8601 datetime with timezone")
        w = ev.get("reminder_window_hours")
        if not isinstance(w, int) or isinstance(w, bool) or not 1 <= w <= 336:
            errs.append("reminder_window_hours must be an integer 1..336")
        if ev.get("simulate_failure") not in (None, "transient", "outage"):
            errs.append("simulate_failure must be null, 'transient' or 'outage'")
        if "use_llm" in ev and not isinstance(ev["use_llm"], bool):
            errs.append("use_llm must be boolean")
    if errs:
        log(s["run_id"], _eid(s), "validate_event", "WARN", "Event failed validation", errors=errs)
        return {"status": "invalid", "errors": errs}
    log(s["run_id"], _eid(s), "validate_event", "INFO", "Event valid")
    return {"status": "valid"}


def reject_event(s: State) -> State:
    summary = {"outcome": "rejected", "reasons": s.get("errors", [])}
    log(s["run_id"], _eid(s), "reject_event", "WARN", "Event rejected; no action taken", **summary)
    return {"status": "rejected", "summary": summary}


def check_duplicate(s: State) -> State:
    claimed, prev = processed_events.claim(s["event"]["event_id"], s["run_id"])
    if not claimed:
        log(s["run_id"], _eid(s), "check_duplicate", "WARN", "Duplicate event ignored",
            previous_run=prev["run_id"], previous_status=prev["status"])
        return {"status": "duplicate", "summary": {"outcome": "duplicate", "previous_run": prev["run_id"],
                                                    "previous_status": prev["status"]}}
    note = "retrying previously failed event" if prev else "first time seen"
    log(s["run_id"], _eid(s), "check_duplicate", "INFO", f"Event claimed ({note})")
    return {"status": "claimed"}


def skip_duplicate(s: State) -> State:
    return {"status": "duplicate"}


def fetch_submissions(s: State) -> State:
    ev, attempt = s["event"], s.get("attempts", 0) + 1
    if attempt > 1:  # exponential backoff before a retry
        time.sleep(config.RETRY_BASE_DELAY_S * 2 ** (attempt - 2))
    try:
        rows = submissions_connector.fetch_submissions(ev["assessment_id"], attempt, ev.get("simulate_failure"))
    except ConnectorError as exc:
        log(s["run_id"], _eid(s), "fetch_submissions", "ERROR", "Connector call failed",
            attempt=attempt, max_attempts=config.CONNECTOR_MAX_ATTEMPTS, error=str(exc))
        return {"attempts": attempt, "status": "fetch_error", "errors": s.get("errors", []) + [str(exc)]}
    log(s["run_id"], _eid(s), "fetch_submissions", "INFO", "Fetched submissions from mock-lms",
        attempt=attempt, count=len(rows), recovered=attempt > 1)
    return {"attempts": attempt, "status": "fetched", "submissions": rows}


def handle_failure(s: State) -> State:
    processed_events.set_status(s["event"]["event_id"], "failed")
    summary = {"outcome": "failed", "attempts": s.get("attempts"), "errors": s.get("errors", []),
               "note": "Dead-lettered. Event can be re-sent with the same event_id once upstream recovers."}
    log(s["run_id"], _eid(s), "handle_failure", "ERROR", "Retries exhausted; run failed safely", **summary)
    return {"status": "failed", "summary": summary}


def classify(s: State) -> State:
    ev = s["event"]
    as_of = _parse_dt(ev["as_of"])
    window = timedelta(hours=ev["reminder_window_hours"])
    recent = timedelta(hours=config.RECENT_REMINDER_HOURS)
    decisions = []
    for r in s.get("submissions", []):
        d = {"submission_id": r.get("submission_id"), "student_name": r.get("student_name"),
             "assessment_id": r.get("assessment_id"), "due_at": r.get("due_at"), "status": r.get("status")}
        due, last = _parse_dt(r.get("due_at")), _parse_dt(r.get("last_reminded_at"))
        if r.get("status") != "pending":
            d.update(category="skip", reason=f"status is '{r.get('status')}'")
        elif not EMAIL_RE.match(str(r.get("email", ""))) or due is None:
            d.update(category="needs_review", reason="invalid email or due date in source record")
        elif last and as_of - last < recent:
            d.update(category="skip", reason=f"reminded within last {config.RECENT_REMINDER_HOURS}h")
        elif due < as_of:
            d.update(category="overdue", reason="deadline passed, still pending")
        elif due - as_of <= window:
            d.update(category="due_soon", reason=f"due within {ev['reminder_window_hours']}h window")
        else:
            d.update(category="skip", reason="deadline outside reminder window")
        d["hours_until_due"] = round((due - as_of).total_seconds() / 3600, 1) if due else None
        decisions.append(d)
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d["category"]] = counts.get(d["category"], 0) + 1
    log(s["run_id"], _eid(s), "classify", "INFO", "Submissions classified", counts=counts)
    return {"decisions": decisions, "status": "classified"}


def draft_reminders(s: State) -> State:
    by_id = {r["submission_id"]: r for r in s["submissions"]}
    allow_llm = s["event"].get("use_llm", True)
    drafts = []
    for i, d in enumerate(x for x in s["decisions"] if x["category"] in ("due_soon", "overdue")):
        sub = by_id[d["submission_id"]]
        content, source, errs = draft_reminder(sub, d["category"], d["hours_until_due"],
                                               allow_llm and i < config.LLM_MAX_DRAFTS_PER_RUN)
        if errs:
            log(s["run_id"], _eid(s), "draft_reminders", "WARN", "LLM drafting failed; used template",
                submission_id=d["submission_id"], errors=errs)
        drafts.append({
            "draft_id": f"{s['run_id'][:8]}-{d['submission_id']}",
            "submission_id": d["submission_id"], "category": d["category"],
            "to": sub["email"], "student_name": sub["student_name"],
            "subject": content["subject"], "body": content["body"], "source": source,
        })
    log(s["run_id"], _eid(s), "draft_reminders", "INFO", "Drafts prepared",
        count=len(drafts), sources=sorted({d["source"] for d in drafts}))
    return {"drafts": drafts, "status": "drafted"}


def human_approval(s: State) -> State:
    processed_events.set_status(s["event"]["event_id"], "awaiting_approval")
    log(s["run_id"], _eid(s), "human_approval", "INFO", "Paused for human approval",
        drafts=len(s["drafts"]))
    review = interrupt({"run_id": s["run_id"], "drafts": s["drafts"]})
    # Validate reviewer input: anything missing or malformed counts as "reject" (safe default)
    reviewer = str((review or {}).get("reviewer", "")).strip()[:60]
    raw = (review or {}).get("decisions") or {}
    decisions = {}
    for d in s["drafts"]:
        item = raw.get(d["draft_id"]) or {}
        action = item.get("action") if item.get("action") in ("approve", "reject") else "reject"
        if not reviewer:
            action = "reject"
        decisions[d["draft_id"]] = {"action": action,
                                    "subject": str(item.get("subject") or d["subject"])[:160],
                                    "body": str(item.get("body") or d["body"])[:1500]}
    approved = sum(1 for v in decisions.values() if v["action"] == "approve")
    log(s["run_id"], _eid(s), "human_approval", "INFO", "Review received",
        reviewer=reviewer or "(missing - all rejected)", approved=approved,
        rejected=len(decisions) - approved)
    return {"review": {"reviewer": reviewer, "decisions": decisions}, "status": "reviewed"}


def dispatch_mock(s: State) -> State:
    review, sent = s["review"], []
    for d in s["drafts"]:
        dec = review["decisions"][d["draft_id"]]
        if dec["action"] != "approve":
            continue
        final = {**d, "subject": dec["subject"], "body": dec["body"]}
        sent.append(email_outbox.send(final, s["run_id"], review["reviewer"]))
    if sent:
        submissions_connector.mark_reminded([d["submission_id"] for d in s["drafts"]
                                             if review["decisions"][d["draft_id"]]["action"] == "approve"],
                                            s["event"]["as_of"])
    log(s["run_id"], _eid(s), "dispatch_mock", "INFO", "Approved reminders written to mock outbox",
        sent=len(sent), real_external_calls=0)
    return {"dispatched": sent, "status": "dispatched"}


def finalize(s: State) -> State:
    decisions = s.get("decisions", [])
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d["category"]] = counts.get(d["category"], 0) + 1
    outcome = "completed" if s.get("drafts") else "no_action"
    summary = {"outcome": outcome, "classified": counts, "drafted": len(s.get("drafts", [])),
               "sent_to_mock_outbox": len(s.get("dispatched", [])), "fetch_attempts": s.get("attempts")}
    processed_events.set_status(s["event"]["event_id"], outcome)
    log(s["run_id"], _eid(s), "finalize", "INFO", "Run finished", **summary)
    return {"status": outcome, "summary": summary}


# ---------------------------------------------------------------- routing
def route_after_validate(s: State) -> str:
    return "reject_event" if s["status"] == "invalid" else "check_duplicate"


def route_after_dedupe(s: State) -> str:
    return "skip_duplicate" if s["status"] == "duplicate" else "fetch_submissions"


def route_after_fetch(s: State) -> str:
    if s["status"] == "fetched":
        return "classify"
    return "fetch_submissions" if s["attempts"] < config.CONNECTOR_MAX_ATTEMPTS else "handle_failure"


def route_after_classify(s: State) -> str:
    return "draft_reminders" if any(d["category"] in ("due_soon", "overdue") for d in s["decisions"]) else "finalize"


def build_graph(checkpointer=None):
    g = StateGraph(State)
    for name, fn in [("receive_trigger", receive_trigger), ("validate_event", validate_event),
                     ("reject_event", reject_event), ("check_duplicate", check_duplicate),
                     ("skip_duplicate", skip_duplicate), ("fetch_submissions", fetch_submissions),
                     ("handle_failure", handle_failure), ("classify", classify),
                     ("draft_reminders", draft_reminders), ("human_approval", human_approval),
                     ("dispatch_mock", dispatch_mock), ("finalize", finalize)]:
        g.add_node(name, fn)
    g.add_edge(START, "receive_trigger")
    g.add_edge("receive_trigger", "validate_event")
    g.add_conditional_edges("validate_event", route_after_validate, ["reject_event", "check_duplicate"])
    g.add_conditional_edges("check_duplicate", route_after_dedupe, ["skip_duplicate", "fetch_submissions"])
    g.add_conditional_edges("fetch_submissions", route_after_fetch,
                            ["classify", "fetch_submissions", "handle_failure"])
    g.add_conditional_edges("classify", route_after_classify, ["draft_reminders", "finalize"])
    g.add_edge("draft_reminders", "human_approval")
    g.add_edge("human_approval", "dispatch_mock")
    g.add_edge("dispatch_mock", "finalize")
    for end in ("reject_event", "skip_duplicate", "handle_failure", "finalize"):
        g.add_edge(end, END)
    return g.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------- runtime API
config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
_conn = sqlite3.connect(config.RUNTIME_DIR / "checkpoints.sqlite", check_same_thread=False)
workflow = build_graph(SqliteSaver(_conn))


def _result(run_id: str) -> dict:
    cfg = {"configurable": {"thread_id": run_id}}
    snap = workflow.get_state(cfg)
    vals = dict(snap.values)
    pending = bool(snap.next) and "human_approval" in snap.next
    return {"run_id": run_id, "status": "awaiting_approval" if pending else vals.get("status"),
            "event": vals.get("event"), "decisions": vals.get("decisions", []),
            "drafts": vals.get("drafts", []), "dispatched": vals.get("dispatched", []),
            "review": vals.get("review"), "summary": vals.get("summary"), "errors": vals.get("errors", [])}


def start_run(event: Any) -> dict:
    run_id = uuid.uuid4().hex[:12]
    workflow.invoke({"run_id": run_id, "event": event}, {"configurable": {"thread_id": run_id}})
    return _result(run_id)


def resume_run(run_id: str, review: dict) -> dict:
    from langgraph.types import Command

    cfg = {"configurable": {"thread_id": run_id}}
    snap = workflow.get_state(cfg)
    if not snap.next or "human_approval" not in snap.next:
        raise ValueError("run is not awaiting approval")
    workflow.invoke(Command(resume=review), cfg)
    return _result(run_id)


def get_run(run_id: str) -> dict | None:
    snap = workflow.get_state({"configurable": {"thread_id": run_id}})
    return _result(run_id) if snap.values else None


def mermaid() -> str:
    return build_graph().get_graph().draw_mermaid()
