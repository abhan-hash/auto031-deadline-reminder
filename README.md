# AUTO-031 · Assessment Deadline Reminder (LangGraph prototype)

Standalone prototype for a fictional client. It **finds pending sample submissions and drafts reminders**, then waits for a human to approve them. Approved reminders go to a **mock outbox**. Nothing is sent to a real recipient, and the code has no real integrations.

- **Workflow engine:** LangGraph (`StateGraph`, conditional edges, `interrupt()` for human approval, SQLite checkpointer)
- **Drafting:** NVIDIA-hosted model through the OpenAI-compatible API (`integrate.api.nvidia.com/v1`), with a deterministic template fallback
- **App:** FastAPI + a static dashboard styled after the Mistral AI site
- **Mock services:** JSON-backed LMS connector, JSONL email outbox, idempotency registry

## Workflow

```
START → receive_trigger → validate_event ─invalid→ reject_event → END
                                 │valid
                          check_duplicate ─repeat→ skip_duplicate → END
                                 │new / previously failed
                     ┌→ fetch_submissions ─3 failures→ handle_failure → END
                     └──retry (backoff)┘ │ok
                              classify ─nothing to send→ finalize → END
                                 │due_soon / overdue
                          draft_reminders  (NVIDIA LLM, max 2 attempts → template)
                                 │
                          human_approval   (graph pauses: interrupt)
                                 │reviewer decision
                          dispatch_mock    (approved only → mock outbox)
                                 │
                             finalize → END
```

The Mermaid export of the compiled graph is in `docs/workflow.mmd`, and the dashboard renders it live from `GET /api/graph`.

### Trigger and input schema
Explicit trigger: `POST /api/runs`, `POST /api/webhook` (optionally guarded by an `X-Webhook-Secret` header), the dashboard, or `scripts/run_scenarios.py` for file events.

| field | rule |
|---|---|
| `event_id` | required, 3–64 chars `[A-Za-z0-9_-]`, used as the idempotency key |
| `event_type` | must be `deadline_check` |
| `triggered_by` | `manual` \| `schedule` \| `webhook` \| `file` |
| `assessment_id` | an id such as `AUTO-031`, or `*` for all assessments |
| `as_of` | ISO-8601 datetime **with timezone** (the simulated clock, so runs are reproducible) |
| `reminder_window_hours` | integer 1–336 |
| `simulate_failure` | `null` \| `transient` \| `outage` (failure injection for tests) |
| `use_llm` | optional boolean |

Unknown fields are rejected. Malformed JSON is passed into the graph so that it is rejected **and logged**.

### Decision rules (`classify`)
| condition | decision |
|---|---|
| status is not `pending` | `skip` |
| bad email or bad due date in the source record | `needs_review` (no draft) |
| reminded within the last 24h | `skip` |
| due date has passed | `overdue` → draft |
| due within the window | `due_soon` → draft |
| due later than the window | `skip` |

### Human approval
The graph stops at `human_approval` using LangGraph `interrupt()`. The checkpoint is stored in SQLite, so a paused run survives a restart. The reviewer can edit the subject and body, then approve or reject each draft. Invalid reviewer input falls back to the safe default: a missing reviewer or a missing decision counts as **reject**. Only approved drafts reach `dispatch_mock`.

### Retries and failure handling
- Mock LMS connector: up to **3 attempts** as a graph self-loop with exponential backoff (0.3s, 0.6s). If all attempts fail, `handle_failure` logs the error, marks the event `failed` (dead letter), and ends the run. Nothing is drafted or sent.
- LLM drafting: up to **2 attempts** per draft, then the template is used. At most 10 LLM drafts per run, as a cost guard on the public demo.

### Repeated events (documented behaviour)
1. **Same `event_id`:** if the earlier run is `in_progress`, `awaiting_approval`, `completed` or `no_action`, the repeat is logged as a duplicate and ignored.
2. **Same `event_id` after a `failed` run:** the event may be re-sent. This is the recovery path after an outage.
3. **New `event_id` for the same students:** students reminded within 24h (using the event's `as_of`) are skipped, so nobody gets two reminders.

### Logging and redaction
`runtime/audit.jsonl` gets one JSON line per node step, containing run_id, event_id, node, level, message and data. Before anything is written, values whose keys look like secrets (`api_key`, `token`, `authorization`, …) are removed. Patterns such as `nvapi-…`, `sk-…`, `Bearer …` and `ghp_…` are removed, and the configured key values are stripped. Email addresses are masked (`a***@students.example.com`). A sample export is in `docs/sample_audit_log.jsonl`.

## Synthetic test events (`events/`)
| file | expected result |
|---|---|
| `01_normal.json` | 3 drafts (S-1001 due soon, S-1003 due soon, S-1004 overdue), then a pause for approval |
| `02_invalid.json` | rejected: missing id, injection attempt in `assessment_id`, bad date, string window, unknown field |
| `03_failure_outage.json` | 3 failed attempts → `failed`, 4 ERROR log lines; re-sending it with `simulate_failure: null` recovers |
| `04_failure_transient.json` | fails twice, recovers on attempt 3 |
| re-send `01_normal.json` | `duplicate` |

Seed data (`data/submissions.json`) has 8 synthetic records covering every decision branch.

## Run locally
```bash
pip install -r requirements.txt
export NVIDIA_API_KEY=nvapi-...          # optional; without it, template drafting is used
uvicorn app.main:app --port 8000         # open http://localhost:8000
python scripts/run_scenarios.py          # acceptance checks, prints PASS/FAIL
```
Environment variables: `NVIDIA_API_KEY`, `LLM_BASE_URL` (default `https://integrate.api.nvidia.com/v1`), `LLM_MODEL` (default `meta/llama-3.1-8b-instruct`), `WEBHOOK_SECRET`, `CONNECTOR_MAX_ATTEMPTS`, `RUNTIME_DIR`.

## Deploy (Render, free tier)
1. On Render, choose **New → Blueprint**, then pick this repo. It reads `render.yaml`.
2. Set `NVIDIA_API_KEY` in the service's Environment tab (`sync: false`, so it is never in git).
3. Open the service URL. The **Reset demo** button restores the seed data.

A `Dockerfile` is included for any container host. On the free tier the disk is temporary, so the demo state resets when the service restarts.

## API
`GET /api/health` · `GET /api/events` · `POST /api/runs` · `POST /api/webhook` · `GET /api/runs` · `GET /api/runs/{id}` · `POST /api/runs/{id}/approve` · `GET /api/logs` · `GET /api/outbox` · `GET /api/submissions` · `GET /api/graph` · `POST /api/reset` · OpenAPI docs at `/docs`

## Project layout
```
app/graph.py        LangGraph workflow (nodes, routing, interrupt, checkpointer)
app/connectors.py   mock LMS, mock email outbox, idempotency registry
app/drafting.py     NVIDIA LLM drafting + template fallback
app/audit_log.py    JSONL audit log + redaction
app/main.py         FastAPI API + dashboard
app/static/         dashboard (HTML/CSS/JS)
data/  events/      synthetic seed data and test events
scripts/run_scenarios.py   acceptance test runner
docs/               workflow export (Mermaid), sample redacted log
```

## Limitations
- The demo is public and has no login. Anyone with the link can approve drafts, which is acceptable here because the outbox is a mock.
- A single process with a file-based store. A real deployment would need a database and authenticated reviewers.
