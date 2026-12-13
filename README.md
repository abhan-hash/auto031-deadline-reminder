# Remindr: Assessment Deadline Reminder (AUTO-031)

**Live demo:** https://auto031-deadline-reminder.onrender.com/

> The demo runs on Render's free tier. If it has been idle, the first load can take about 30–60 seconds while the server wakes up.

## What is this?

Every course has students who leave submissions to the last minute. Someone on the course team has to find those students and send them a reminder.

Remindr automates that job safely:

1. It looks through the (sample) submission list for anyone who **hasn't submitted yet**.
2. It decides who needs a reminder: **due soon**, **already overdue**, or **leave alone**.
3. It **writes a short, polite reminder** for each of them using an AI model.
4. It **stops and waits for a person** to read, edit and approve each reminder.
5. Only approved reminders go to a **pretend outbox**. No real email is ever sent.
6. It **keeps a log of every step**, with private details hidden.

This is a prototype for a fictional client. All students, emails and services are made up.

## Try the demo in 2 minutes

1. Open the [live demo](https://auto031-deadline-reminder.onrender.com/).
2. In **"Pick an event"**, choose **Normal event** and click **Run workflow**. The orange panel shows each step the workflow took.
3. Scroll to **Human approval**. You'll see three drafted reminders. Edit them if you want, mark each one **Approve** or **Reject**, enter your name, and submit.
4. Scroll to **Go deeper** to see the approved reminders in the mock outbox, the audit log, and the workflow diagram.
5. Try the other events:
   - **Invalid event**: a broken request. It's rejected and nothing else happens.
   - **Simulated outage**: the data source is down. The workflow tries 3 times, then stops safely and logs the failure.
   - **Transient failure**: the data source fails twice, then works. The workflow recovers on its own.
   - **Repeated event**: the same request sent again. It's recognised and ignored, so nobody gets a second email.
6. Click **Reset demo** in the top bar to start fresh.

## How the decisions are made

| Student's situation | What Remindr does |
|---|---|
| Already submitted | Nothing |
| Pending, due within the next 48 hours | Drafts a "due soon" reminder |
| Pending, deadline already passed | Drafts an "overdue" reminder |
| Reminded in the last 24 hours | Nothing (no spamming) |
| Email address or due date is broken | Flags it for a person to check, no draft |
| Due later than 48 hours | Nothing yet |

The sample data has 8 students, arranged so that every row in this table shows up at least once.

## How it works

The workflow is built with **LangGraph**. Each step is a node in a graph, and the arrows decide where the request goes next.

```
Trigger → Validate ──(broken)──────────────→ Reject & log
             │
        Already seen? ──(yes)──────────────→ Ignore & log
             │
      Fetch submissions ──(3 failures)─────→ Stop safely & log
         ↺ retry up to 3×
             │
     Decide for each student ──(nobody)────→ Finish & log
             │
       Draft reminders (AI, template backup)
             │
     ⏸ Human approval (the workflow pauses here)
             │
     Send approved ones to the mock outbox
             │
         Finish & log
```

### Main features
- **Explicit trigger:** the workflow starts only from an event, sent from the dashboard, the API, or a test file.
- **Validation:** missing fields, bad dates, wrong types and unknown fields are rejected before any work is done.
- **Human in the loop:** LangGraph's `interrupt()` pauses the run until a reviewer decides. If the reviewer gives no name or skips a draft, that draft counts as rejected.
- **Bounded retries:** the data source gets at most 3 tries with a short wait between them. The AI writer gets 2 tries, then a fixed template is used instead.
- **Repeat protection:** each event has an ID, and an ID that has already been handled is ignored. The exception is an event that failed: it can be sent again once the problem is fixed.
- **Safe by design:** both connectors (the student list and the outbox) are mocks. Every outbox record is labelled *SIMULATED*.
- **Private logs:** API keys and tokens are removed and emails are masked (`a***@students.example.com`) before anything is written to the log.

## Tech stack

| Part | Tool |
|---|---|
| Workflow engine | LangGraph (StateGraph, conditional edges, interrupt, SQLite checkpoints) |
| AI drafting | Nebius Token Factory, `meta-llama/Llama-3.3-70B-Instruct` (OpenAI-compatible API) |
| Web server and API | Python, FastAPI, Uvicorn |
| Dashboard | Plain HTML, CSS and JavaScript; Mermaid for the graph diagram |
| Mock data | JSON files and JSONL logs |
| Hosting | Render (free tier), Dockerfile included |

## Run it on your own machine

```bash
git clone https://github.com/abhan-hash/auto031-deadline-reminder.git
cd auto031-deadline-reminder
pip install -r requirements.txt

export LLM_API_KEY=your_key_here    # optional; without it, the template writer is used
uvicorn app.main:app --port 8000      # then open http://localhost:8000
```

Run all the acceptance checks in one go:

```bash
python scripts/run_scenarios.py
```

It runs the normal, invalid, outage, recovery and repeat scenarios against the mock services and prints PASS/FAIL for each. All 14 checks pass.

### Settings (environment variables)
| Name | What it does | Default |
|---|---|---|
| `LLM_API_KEY` | Nebius Token Factory key (`NVIDIA_API_KEY` also accepted) | empty (template mode) |
| `LLM_MODEL` | Which model to use | `meta-llama/Llama-3.3-70B-Instruct` |
| `LLM_BASE_URL` | AI API address | `https://api.tokenfactory.nebius.com/v1` |
| `WEBHOOK_SECRET` | If set, `/api/webhook` requires the `X-Webhook-Secret` header | empty |
| `CONNECTOR_MAX_ATTEMPTS` | Retries for the data source | `3` |

Secrets are read only from environment variables. They are never stored in the code or the repo.

### Deploy your own copy
In Render, choose **New → Blueprint** and select this repo. Render reads `render.yaml`. Add `LLM_API_KEY` in the Environment tab, and you're done.

## What's in the repo

```
app/graph.py         the LangGraph workflow: every step and every branch
app/connectors.py    mock student list, mock outbox, repeat-event registry
app/drafting.py      AI reminder writer with template backup
app/audit_log.py     step-by-step log with secret hiding
app/main.py          web server and API
app/static/          the dashboard
data/                8 sample students
events/              test events: normal, invalid, outage, transient failure
scripts/             acceptance test runner, screenshot script
docs/                exported workflow diagram and a sample log
```

## Test events

| File | What should happen |
|---|---|
| `events/01_normal.json` | 3 reminders drafted (2 due soon, 1 overdue), then a pause for approval |
| `events/02_invalid.json` | Rejected with 5 clear reasons; nothing fetched or drafted |
| `events/03_failure_outage.json` | 3 failed tries, then "failed" with the errors logged; sending it again after recovery works |
| `events/04_failure_transient.json` | Fails twice, succeeds on the 3rd try |
| `01_normal.json` sent again | Recognised as a repeat and ignored |

## API (for the curious)
Interactive docs are at [`/docs`](https://auto031-deadline-reminder.onrender.com/docs).

`POST /api/runs` starts a run · `POST /api/runs/{id}/approve` submits a review · `GET /api/runs` · `GET /api/logs` · `GET /api/outbox` · `GET /api/submissions` · `GET /api/graph` · `POST /api/reset`

## Known limits
- The public demo has no login, so anyone with the link can approve drafts. That's fine here because the outbox is fake.
- Data lives in local files on a free server, so it resets when the server restarts. A real version would use a database and signed-in reviewers.
