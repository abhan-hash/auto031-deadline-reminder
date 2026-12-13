"""FastAPI server: dashboard + REST API around the LangGraph workflow."""
import json
import secrets as _secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .audit_log import read_logs, redact
from .connectors import email_outbox, reset_demo_state, submissions_connector
from .drafting import active_model
from .graph import get_run, mermaid, resume_run, start_run

MAX_BODY = 16_000
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Assessment Deadline Reminder (AUTO-031)", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


async def _read_event(request: Request):
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "payload too large")
    try:
        return json.loads(raw or b"null")
    except json.JSONDecodeError:
        # Malformed JSON is still passed to the graph so it is rejected *and logged* by validate_event
        return raw.decode("utf-8", "replace")[:500]


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "llm": config.LLM_PROVIDER if config.llm_enabled() else "template-only",
            "model": active_model() if config.llm_enabled() else None, "external_actions": "mock-only"}


@app.get("/api/events")
def sample_events():
    out = []
    for f in sorted(config.EVENTS_DIR.glob("*.json")):
        out.append({"name": f.stem, "payload": json.loads(f.read_text(encoding="utf-8"))})
    return out


@app.post("/api/runs")
async def create_run(request: Request):
    return redact(start_run(await _read_event(request)))


@app.post("/api/webhook")
async def webhook(request: Request):
    if config.WEBHOOK_SECRET:
        given = request.headers.get("x-webhook-secret", "")
        if not _secrets.compare_digest(given, config.WEBHOOK_SECRET):
            raise HTTPException(401, "bad webhook secret")
    return redact(start_run(await _read_event(request)))


@app.get("/api/runs")
def list_runs():
    seen, runs = set(), []
    for row in reversed(read_logs(limit=5000)):
        rid = row["run_id"]
        if rid in seen:
            continue
        seen.add(rid)
        r = get_run(rid)
        if r:
            event_id = r["event"].get("event_id") if isinstance(r["event"], dict) else None
            runs.append({"run_id": rid, "event_id": event_id, "status": r["status"],
                         "summary": redact(r["summary"]), "started": row["ts"]})
    return runs[:50]


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    r = get_run(run_id)
    if not r:
        raise HTTPException(404, "run not found")
    return redact_for_reviewer(r)


def redact_for_reviewer(r: dict) -> dict:
    # Reviewer needs the real recipient address to approve; everything else is redacted.
    drafts = r.get("drafts", [])
    out = redact({k: v for k, v in r.items() if k != "drafts"})
    out["drafts"] = drafts
    return out


@app.post("/api/runs/{run_id}/approve")
async def approve(run_id: str, request: Request):
    body = await request.json()
    if not isinstance(body, dict) or not str(body.get("reviewer", "")).strip():
        raise HTTPException(422, "reviewer name is required")
    if not isinstance(body.get("decisions"), dict):
        raise HTTPException(422, "decisions must be an object keyed by draft_id")
    try:
        return redact_for_reviewer(resume_run(run_id, body))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/logs")
def logs(run_id: str | None = None, limit: int = 200):
    return read_logs(limit=min(limit, 1000), run_id=run_id)


@app.get("/api/outbox")
def outbox():
    return redact(email_outbox.all())


@app.get("/api/submissions")
def submissions():
    return redact(submissions_connector.all())


@app.get("/api/graph")
def graph():
    return JSONResponse({"mermaid": mermaid()})


@app.post("/api/reset")
def reset():
    reset_demo_state()
    return {"ok": True}
