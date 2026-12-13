"""Build the presentation (PPTX) from screenshots in shots/. Run: python scripts/build_deck.py"""
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "shots"
OUT = ROOT / "AUTO-031_Deadline_Reminder.pptx"
LIVE = "auto031-deadline-reminder.onrender.com"
REPO = "github.com/abhan-hash/auto031-deadline-reminder"

C = {k: RGBColor.from_string(v) for k, v in dict(
    cream="FFFAEB", cream2="FFF3D6", grey="EFEDE6", line="E3DDCC", ink="111111", muted="6B675E",
    y1="FFD800", y2="FFAF00", o1="FF8205", o2="FA500F", r1="E10500", navy="1C1D2B", navy2="2E2F42",
    white="FFFFFF", green="1F9D55", soft="A9AABB").items()}
FONT = "Arial"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
W, H = 13.333, 7.5


def rect(s, x, y, w, h, color, line=None, shape=MSO_SHAPE.RECTANGLE):
    sh = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb = C[color]
    if line:
        sh.line.color.rgb = C[line]; sh.line.width = Pt(0.75)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def text(s, x, y, w, h, body, size=14, color="ink", bold=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, font=FONT, spacing=1.1):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame; tf.word_wrap = True; tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    lines = body if isinstance(body, list) else [body]
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align; p.line_spacing = spacing
        segs = ln if isinstance(ln, list) else [(ln, {})] if isinstance(ln, str) else [ln]
        for seg in segs:
            t, o = (seg, {}) if isinstance(seg, str) else seg
            r = p.add_run(); r.text = t
            r.font.name = o.get("font", font); r.font.size = Pt(o.get("size", size))
            r.font.bold = o.get("bold", bold); r.font.color.rgb = C[o.get("color", color)]
        if i:
            p.space_before = Pt(6)
    return tb


def bg(s, color="cream", grid=True):
    rect(s, 0, 0, W, H, color)
    if grid and color == "cream":
        for gx in (2.2, 4.4, 6.6, 8.8, 11.0):
            ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(gx), 0, Inches(gx), Inches(H))
            ln.line.color.rgb = C["line"]; ln.line.width = Pt(0.5)


def bars(s):
    for i, c in enumerate(("y2", "o1", "o2", "r1")):
        rect(s, 0, H - 0.2 + i * 0.05, W, 0.05, c)


def page_no(s, n, dark=False):
    text(s, W - 1.2, H - 0.55, 0.8, 0.3, f"{n:02d}", 10, "soft" if dark else "muted", align=PP_ALIGN.RIGHT)
    text(s, 0.6, H - 0.55, 6, 0.3, "Remindr · AUTO-031 Assessment Deadline Reminder", 10, "soft" if dark else "muted")


def logo(s, x, y, px=0.09, colors=("y1", None, "y1", "o2", "o2", "o2", "r1", None, "r1")):
    for i, c in enumerate(colors):
        if c:
            rect(s, x + (i % 3) * px, y + (i // 3) * px, px, px, c)


def kicker(s, x, y, label, color="o2"):
    rect(s, x, y + 0.06, 0.14, 0.14, color)
    text(s, x + 0.25, y, 6, 0.3, label.upper(), 11, "muted", bold=True)


def title(s, t, y=0.75, size=34, color="ink", x=0.6, w=12):
    text(s, x, y, w, 1.3, t, size, color, spacing=1.0)


def image(s, name, x, y, maxw, maxh, border=True):
    p = SHOTS / name
    iw, ih = Image.open(p).size
    scale = min(maxw / iw, maxh / ih)
    w, h = iw * scale, ih * scale
    x0, y0 = x + (maxw - w) / 2, y + (maxh - h) / 2
    if border:
        rect(s, x0 - 0.04, y0 - 0.04, w + 0.08, h + 0.08, "line")
    s.shapes.add_picture(str(p), Inches(x0), Inches(y0), Inches(w), Inches(h))
    return x0, y0, w, h


def pixel_frame(s, x, y, w, h, color="o2", name=None, pad=0.3):
    rect(s, x, y, w, h, color)
    rect(s, x, y, 0.45, 0.45, "y2" if color != "y2" else "o1")
    rect(s, x + w - 0.45, y + h - 0.45, 0.45, 0.45, "r1")
    rect(s, x + w - 0.9, y + h - 0.45, 0.45, 0.45, "o1")
    if name:
        image(s, name, x + pad, y + pad, w - 2 * pad, h - 2 * pad, border=False)


def table(s, x, y, w, rows, colw, size=11, head="cream2", rowh=0.36):
    n, m = len(rows), len(rows[0])
    gt = s.shapes.add_table(n, m, Inches(x), Inches(y), Inches(w), Inches(rowh * n)).table
    for j, cw in enumerate(colw):
        gt.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        gt.rows[i].height = Inches(rowh)
        for j, val in enumerate(row):
            cell = gt.cell(i, j)
            cell.fill.solid(); cell.fill.fore_color.rgb = C[head] if i == 0 else C["white"]
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            tf = cell.text_frame; tf.word_wrap = True
            p = tf.paragraphs[0]; p.text = ""
            r = p.add_run(); r.text = str(val)
            r.font.name = FONT; r.font.size = Pt(size - (1 if i == 0 else 0))
            r.font.bold = i == 0; r.font.color.rgb = C["muted"] if i == 0 else C["ink"]
    return gt


def bullets(s, x, y, w, items, size=14, gap=8, dot="o2", color="ink"):
    cy = y
    for it in items:
        head, _, rest = it.partition("|")
        rect(s, x, cy + 0.08, 0.1, 0.1, dot)
        body = [[(head, {"bold": bool(rest)}), (rest, {})]] if rest else [it]
        tb = text(s, x + 0.25, cy, w - 0.25, 0.6, body, size, color)
        lines = max(1, int(len(it) * size / 72 / (w - 0.25) * 0.55) + 1)
        cy += lines * size / 72 * 1.25 + gap / 72 + 0.08
    return cy


def new(dark=False):
    s = prs.slides.add_slide(BLANK)
    bg(s, "navy" if dark else "cream", grid=not dark)
    return s


n = 0

# 1 — Title
s = new(); n += 1
rect(s, 0, 4.3, 1.4, 1.4, "y2"); rect(s, 0, 5.7, 1.4, 1.6, "o2"); rect(s, 1.4, 6.5, 0.8, 0.8, "y2")
rect(s, 1.4, 6.2, 0.3, 0.3, "r1"); rect(s, W - 1.5, 5.8, 1.5, 1.5, "o2")
d = rect(s, W - 1.75, 3.9, 1.0, 1.0, "o2", shape=MSO_SHAPE.DIAMOND)
logo(s, 6.25, 0.9, 0.28)
text(s, 1.5, 2.2, 10.3, 1.0, "Pending submissions,", 54, align=PP_ALIGN.CENTER)
text(s, 1.5, 3.1, 10.3, 1.0, "reminded on time.", 54, align=PP_ALIGN.CENTER)
text(s, 2.5, 4.25, 8.3, 0.8, "Remindr: an assessment deadline reminder prototype built with LangGraph, "
     "Nebius Token Factory and a human approval step.", 16, "muted", align=PP_ALIGN.CENTER)
rect(s, 3.9, 5.35, 5.5, 0.5, "white", line="line")
text(s, 3.9, 5.35, 5.5, 0.5, "AUTO-031 · AI Automations · Individual assignment", 13, align=PP_ALIGN.CENTER,
     anchor=MSO_ANCHOR.MIDDLE)
text(s, 2.5, 6.2, 8.3, 0.6, [f"Live demo: {LIVE}", f"Code: {REPO}"], 12, "muted", align=PP_ALIGN.CENTER)
bars(s)

# 2 — The problem
s = new(); n += 1
kicker(s, 0.6, 0.45, "The brief")
title(s, "Find students who haven't submitted.\nRemind them, but only after a person says yes.")
bullets(s, 0.6, 2.6, 5.8, [
    "The client|  A fictional course team. No real company, no real integration.",
    "The job|  Find pending sample submissions and draft deadline reminders.",
    "The rule|  No reminder leaves without human approval. Every connector is a mock.",
    "The proof|  Normal, invalid, failure and repeated events all behave as documented.",
], 15, gap=14)
rect(s, 7.0, 2.5, 5.7, 4.2, "grey")
text(s, 7.3, 2.75, 5.2, 0.4, "Mandatory requirements", 13, "muted", bold=True)
reqs = ["Explicit trigger", "Validation", "Decision logic", "Logged output", "Mock connectors",
        "Bounded retries", "Human approval before external action"]
for i, r_ in enumerate(reqs):
    yy = 3.25 + i * 0.47
    rect(s, 7.3, yy, 5.1, 0.38, "white", line="line")
    rect(s, 7.42, yy + 0.12, 0.14, 0.14, ("y2", "o1", "o2", "r1")[i % 4])
    text(s, 7.7, yy, 4.0, 0.38, r_, 13, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 11.3, yy, 1.0, 0.38, "done", 11, "green", bold=True, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.RIGHT)
page_no(s, n); bars(s)

# 3 — Prototype at a glance
s = new(); n += 1
kicker(s, 0.6, 0.45, "The prototype")
title(s, "A live dashboard to trigger, review and audit.", size=30)
pixel_frame(s, 0.6, 1.65, 8.0, 5.2, "o2", "01_hero.png", pad=0.35)
bullets(s, 9.0, 1.9, 3.8, [
    "Pick an event|  normal, invalid, outage, glitch, repeat",
    "Watch the path|  every graph node lights up as it runs",
    "Review drafts|  edit, approve or reject each one",
    "Audit|  mock outbox, redacted log, live graph",
], 13, gap=14)
text(s, 9.0, 6.0, 3.8, 0.6, [f"{LIVE}"], 12, "o2", bold=True)
page_no(s, n); bars(s)

# 4 — Architecture
s = new(); n += 1
kicker(s, 0.6, 0.45, "Architecture")
title(s, "Four layers. Only mocks at the edges.", size=30)


def box(x, y, w, h, head, sub, fill="white", hc="ink", sc="muted", edge="line"):
    rect(s, x, y, w, h, fill, line=edge)
    text(s, x + 0.15, y + 0.12, w - 0.3, 0.35, head, 13, hc, bold=True)
    text(s, x + 0.15, y + 0.5, w - 0.3, h - 0.55, sub, 10.5, sc)


def arrow(x1, y1, x2, y2, color="o2"):
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = C[color]; c.line.width = Pt(1.75)
    c.line._get_or_add_ln().append(c.line._get_or_add_ln().makeelement(
        "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"}))


text(s, 0.6, 1.75, 2.6, 0.3, "1 · TRIGGER", 10, "muted", bold=True)
box(0.6, 2.05, 2.6, 1.05, "Dashboard", "Event picker, JSON editor, review cards")
box(0.6, 3.25, 2.6, 1.05, "REST / Webhook", "POST /api/runs\nPOST /api/webhook (secret)")
box(0.6, 4.45, 2.6, 1.05, "Test files", "events/*.json\nscripts/run_scenarios.py")
text(s, 3.7, 1.75, 2.4, 0.3, "2 · API", 10, "muted", bold=True)
box(3.7, 2.05, 2.4, 3.45, "FastAPI", "Body size limit\nMalformed JSON passed on to be rejected and logged\nReviewer input checks\nRedacted responses\nOpenAPI at /docs",
    fill="cream2")
text(s, 6.6, 1.75, 3.0, 0.3, "3 · WORKFLOW", 10, "muted", bold=True)
rect(s, 6.6, 2.05, 3.0, 3.45, "o2")
text(s, 6.8, 2.17, 2.6, 0.35, "LangGraph StateGraph", 13, "white", bold=True)
for i, nm in enumerate(["validate · dedupe", "fetch (retry ×3)", "classify", "draft (LLM ×2 → template)",
                        "⏸ human_approval", "dispatch_mock · finalize"]):
    rect(s, 6.8, 2.6 + i * 0.46, 2.6, 0.38, "white")
    text(s, 6.92, 2.6 + i * 0.46, 2.4, 0.38, nm, 10.5, anchor=MSO_ANCHOR.MIDDLE, font="Consolas")
text(s, 10.1, 1.75, 2.7, 0.3, "4 · SERVICES (MOCK / LOCAL)", 10, "muted", bold=True)
box(10.1, 2.05, 2.7, 0.8, "Mock LMS", "submissions.json + failure injection")
box(10.1, 2.95, 2.7, 0.8, "Mock email outbox", "outbox.jsonl · marked SIMULATED")
box(10.1, 3.85, 2.7, 0.8, "Nebius Token Factory", "OpenAI-compatible LLM API · key in env")
box(10.1, 4.75, 2.7, 0.75, "State & logs", "SQLite checkpoints · audit.jsonl")
for yy in (2.57, 3.77, 4.97):
    arrow(3.2, yy, 3.7, yy)
arrow(6.1, 3.77, 6.6, 3.77)
for yy in (2.45, 3.35, 4.25, 5.12):
    arrow(9.6, yy, 10.1, yy)
rect(s, 0.6, 5.85, 12.2, 0.85, "navy")
text(s, 0.85, 5.85, 11.8, 0.85, [[("Safety line:  ", {"bold": True, "color": "y1"}),
     ("the only network call leaves through the drafting node, to the LLM. Everything else is local and mock. "
      "Real external actions: 0.", {"color": "white"})]], 13, anchor=MSO_ANCHOR.MIDDLE)
page_no(s, n); bars(s)

# 5 — Workflow graph
s = new(); n += 1
kicker(s, 0.6, 0.45, "LangGraph workflow")
title(s, "Twelve nodes, four exits,\none pause for a human.", size=30)
nodes = [("receive_trigger", "Stamp run_id, log raw event", "o2"),
         ("validate_event", "Schema checks → reject_event", "o2"),
         ("check_duplicate", "Idempotency → skip_duplicate", "o2"),
         ("fetch_submissions", "Mock LMS · self-loop retry ×3 → handle_failure", "o1"),
         ("classify", "due_soon · overdue · skip · needs_review", "y2"),
         ("draft_reminders", "Nebius LLM, template fallback", "y2"),
         ("human_approval", "interrupt() · resume with reviewer decisions", "r1"),
         ("dispatch_mock", "Approved only → mock outbox", "o2"),
         ("finalize", "Summary + registry status", "o2")]
for i, (nm, sub, col) in enumerate(nodes):
    yy = 2.3 + i * 0.5
    rect(s, 0.6, yy, 0.38, 0.38, col)
    text(s, 0.6, yy, 0.38, 0.38, str(i + 1), 11, "white", bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 1.15, yy - 0.01, 2.6, 0.4, nm, 12.5, font="Consolas", bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 3.75, yy - 0.01, 4.3, 0.4, sub, 11.5, "muted", anchor=MSO_ANCHOR.MIDDLE)
pixel_frame(s, 8.6, 0.6, 4.2, 6.2, "y2", "12_graph.png", pad=0.3)
text(s, 8.6, 6.85, 4.2, 0.3, "Exported with draw_mermaid() from the compiled graph", 9.5, "muted", align=PP_ALIGN.CENTER)
page_no(s, n); bars(s)

# 6 — Input schema & validation
s = new(); n += 1
kicker(s, 0.6, 0.45, "Trigger & validation")
title(s, "Bad input stops at the door.", size=30)
table(s, 0.6, 1.75, 6.0, [
    ["Field", "Rule"],
    ["event_id", "3–64 chars [A-Za-z0-9_-] · idempotency key"],
    ["event_type", "must be deadline_check"],
    ["triggered_by", "manual · schedule · webhook · file"],
    ["assessment_id", "id like AUTO-031, or *"],
    ["as_of", "ISO-8601 with timezone (simulated clock)"],
    ["reminder_window_hours", "integer 1–336"],
    ["simulate_failure", "null · transient · outage"],
    ["(anything else)", "rejected as unknown field"],
], [2.1, 3.9], size=11)
text(s, 0.6, 5.3, 6.0, 1.2, "The invalid test event fails 5 rules at once. It is rejected and logged, "
     "and the graph never reaches the data source. Malformed JSON follows the same path.", 13, "muted")
pixel_frame(s, 7.0, 1.6, 5.8, 5.2, "r1", "06_invalid.png", pad=0.3)
page_no(s, n); bars(s)

# 7 — Decisions
s = new(); n += 1
kicker(s, 0.6, 0.45, "Decision logic")
title(s, "Who gets a reminder, and why.", size=30)
table(s, 0.6, 1.75, 6.3, [
    ["Situation", "Decision"],
    ["Status is not pending", "skip"],
    ["Bad email or due date in source", "needs_review (no draft)"],
    ["Reminded in last 24h", "skip (anti-spam)"],
    ["Deadline passed", "overdue → draft"],
    ["Due within the window (48h)", "due_soon → draft"],
    ["Due later", "skip"],
], [3.6, 2.7], size=12, rowh=0.42)
text(s, 0.6, 5.0, 6.3, 1.4, "8 synthetic students cover every branch. For the normal event at 09:00 IST: "
     "2 due soon, 1 overdue, 1 flagged for review, 4 skipped.", 13, "muted")
image(s, "04_decisions.png", 7.2, 1.8, 5.6, 2.4)
image(s, "02_trigger_normal.png", 7.2, 4.35, 5.6, 2.55)
page_no(s, n); bars(s)

# 8 — Drafting & human approval
s = new(); n += 1
kicker(s, 0.6, 0.45, "Drafting & human approval")
title(s, "The AI writes. A person decides.", size=30)
pixel_frame(s, 0.6, 1.6, 8.2, 4.5, "y2", "03_review.png", pad=0.3)
bullets(s, 9.2, 1.75, 3.6, [
    "Nebius Token Factory|  Llama-3.3-70B via OpenAI-compatible API, facts-only prompt, JSON reply",
    "Fallback|  2 attempts, then a fixed template, so a draft is always produced",
    "Pause|  LangGraph interrupt(), checkpoint saved in SQLite",
    "Safe default|  no reviewer or no decision → reject",
    "Editable|  subject and body can be changed before approval",
], 12.5, gap=12)
text(s, 0.6, 6.3, 8.2, 0.5, "Nothing reaches the outbox until 'Submit decision'. Only approved drafts are dispatched.",
     12, "muted")
page_no(s, n); bars(s)

# 9 — Failure & recovery
s = new(); n += 1
kicker(s, 0.6, 0.45, "Failure & recovery")
title(s, "When the source breaks, the run stops safely.", size=30)
image(s, "07_outage.png", 0.6, 1.7, 6.0, 3.5)
image(s, "08_transient.png", 6.9, 1.7, 5.9, 3.5)
text(s, 0.6, 5.35, 6.0, 1.3, [[("Outage  ", {"bold": True, "color": "r1"}),
     ("Mock LMS returns 503 three times. Backoff 0.3s → 0.6s, then handle_failure logs it and marks the event failed. "
      "Nothing is drafted.", {})]], 12.5)
text(s, 6.9, 5.35, 5.9, 1.3, [[("Recovery  ", {"bold": True, "color": "green"}),
     ("A transient timeout fails twice and succeeds on attempt 3 in the same run. A failed event_id can be re-sent "
      "once upstream is back.", {})]], 12.5)
page_no(s, n); bars(s)

# 10 — Repeated events
s = new(); n += 1
kicker(s, 0.6, 0.45, "Repeated events")
title(s, "Same event twice? Nobody gets two emails.", size=30)
for i, (h_, b_, col) in enumerate([
    ("Same event_id", "Already in progress, awaiting approval, completed or no_action → logged as duplicate, ignored.", "o2"),
    ("Same event_id, previously failed", "Allowed through. This is the recovery path after an outage.", "y2"),
    ("New event_id, same students", "Anyone reminded within 24h (by the event's as_of) is skipped.", "r1")]):
    yy = 1.9 + i * 1.5
    rect(s, 0.6, yy, 5.6, 1.3, "white", line="line"); rect(s, 0.6, yy, 0.12, 1.3, col)
    text(s, 0.95, yy + 0.15, 5.1, 0.4, h_, 14, bold=True)
    text(s, 0.95, yy + 0.55, 5.1, 0.7, b_, 12, "muted")
pixel_frame(s, 6.6, 1.6, 6.2, 5.2, "o2", "09_repeat.png", pad=0.3)
page_no(s, n); bars(s)

# 11 — Logging & security (dark)
s = new(dark=True); n += 1
kicker(s, 0.6, 0.45, "Logging & security", "y1")
title(s, "Every step logged. No secret ever written.", size=30, color="white")
image(s, "11_deeper.png", 0.6, 1.7, 7.6, 3.9, border=False)
bullets(s, 8.6, 1.8, 4.2, [
    "JSONL audit log|  run_id, event_id, node, level, message, data",
    "Redaction|  api_key / token / authorization keys removed; nvapi-, sk-, Bearer, ghp_ patterns stripped",
    "Masking|  emails become a***@students.example.com",
    "Secrets|  environment variables only; Render sync:false",
    "Webhook|  optional shared secret, constant-time compare",
], 12.5, gap=12, dot="y1", color="white")
text(s, 0.6, 5.85, 7.6, 0.6, "Mock outbox · audit log · live workflow graph, all on the dashboard", 11, "soft")
page_no(s, n, dark=True); bars(s)

# 12 — Tech stack
s = new(); n += 1
kicker(s, 0.6, 0.45, "Tech stack")
title(s, "Small, standard, easy to run.", size=30)
stack = [("Workflow", "LangGraph 1.2", "StateGraph, conditional edges, interrupt, SQLite checkpointer", "o2"),
         ("AI", "Nebius Token Factory", "Llama-3.3-70B-Instruct, OpenAI-compatible API", "y2"),
         ("API", "FastAPI + Uvicorn", "REST + webhook, OpenAPI docs", "o1"),
         ("UI", "HTML / CSS / JS", "No framework; Mermaid for the graph", "r1"),
         ("Data", "JSON + JSONL", "Seed data, outbox, idempotency registry, audit log", "o2"),
         ("Ops", "Render + Docker", "render.yaml blueprint, health check, Git/GitHub", "y2")]
for i, (k, t_, d_, col) in enumerate(stack):
    cx, cy = 0.6 + (i % 3) * 4.15, 1.8 + (i // 3) * 2.45
    rect(s, cx, cy, 3.95, 2.2, "white", line="line")
    rect(s, cx, cy, 3.95, 0.12, col)
    text(s, cx + 0.25, cy + 0.35, 3.5, 0.3, k.upper(), 10, "muted", bold=True)
    text(s, cx + 0.25, cy + 0.7, 3.5, 0.5, t_, 20)
    text(s, cx + 0.25, cy + 1.3, 3.5, 0.8, d_, 11.5, "muted")
page_no(s, n); bars(s)

# 13 — Acceptance checks
s = new(); n += 1
kicker(s, 0.6, 0.45, "Acceptance checks")
title(s, "14 of 14 checks pass.", size=30)
table(s, 0.6, 1.7, 7.4, [
    ["Gate", "Result"],
    ["Normal event finds pending + drafts reminders", "PASS · 3 drafts"],
    ["Nothing sent before approval", "PASS · outbox empty"],
    ["Only approved drafts dispatched", "PASS · 2 of 3"],
    ["Invalid event rejected (incl. malformed JSON)", "PASS · 5 reasons"],
    ["Outage: bounded retries + failure logged", "PASS · 3 tries, 4 ERROR lines"],
    ["Failed event re-sent after recovery", "PASS"],
    ["Transient failure recovers", "PASS · attempt 3"],
    ["Repeated event ignored", "PASS · duplicate"],
    ["Reminded students skipped by new event", "PASS"],
    ["No real external action · emails masked", "PASS"],
], [4.9, 2.5], size=11, rowh=0.4)
rect(s, 8.4, 1.7, 4.4, 4.4, "navy")
text(s, 8.7, 1.95, 3.8, 0.3, "ONE COMMAND", 10, "y1", bold=True)
text(s, 8.7, 2.35, 3.8, 0.5, "python scripts/run_scenarios.py", 12.5, "white", font="Consolas")
text(s, 8.7, 3.0, 3.8, 2.8, ["PASS  normal: pauses for approval", "PASS  invalid: rejected", "PASS  outage: bounded retries",
     "PASS  transient: recovered", "PASS  repeat: duplicate ignored", "…", "14/14 checks passed."], 10.5, "soft",
     font="Consolas")
page_no(s, n); bars(s)

# 14 — Plan & delivery
s = new(); n += 1
kicker(s, 0.6, 0.45, "Three-day plan → delivered")
title(s, "From map to deployed demo.", size=30)
for i, (d_, h_, items, col) in enumerate([
    ("Day 1", "Map", ["Trigger + input schema", "Node list & routing", "Expected outputs", "Synthetic test events"], "y2"),
    ("Day 2", "Build", ["LangGraph workflow", "Error branches", "Mock LMS + outbox", "Normal & invalid runs"], "o2"),
    ("Day 3", "Harden & ship", ["Failure / recovery tests", "Log review + redaction", "Graph export + setup notes", "Deployed on Render"], "r1")]):
    cx = 0.6 + i * 4.15
    rect(s, cx, 1.8, 3.95, 3.7, "white", line="line"); rect(s, cx, 1.8, 3.95, 0.7, col)
    text(s, cx + 0.25, 1.8, 3.5, 0.7, [[(d_ + "  ", {"bold": True, "color": "white"}), (h_, {"color": "white"})]], 16,
         anchor=MSO_ANCHOR.MIDDLE)
    bullets(s, cx + 0.25, 2.75, 3.5, items, 13, gap=10)
rect(s, 0.6, 5.8, 12.2, 0.9, "grey")
text(s, 0.9, 5.8, 11.8, 0.9, [[("Deliverables  ", {"bold": True}),
     ("GitHub repo · README with setup & implementation notes · Mermaid export · sample redacted log · this deck", {"color": "muted"})]],
     13, anchor=MSO_ANCHOR.MIDDLE)
page_no(s, n); bars(s)

# 15 — Thanks
s = new(); n += 1
rect(s, 0, 4.6, 1.2, 1.2, "y2"); rect(s, 0, 5.8, 1.2, 1.5, "o2"); rect(s, W - 1.3, 5.9, 1.3, 1.4, "r1")
rect(s, W - 2.4, 6.5, 1.1, 0.8, "y2")
logo(s, 5.9, 1.0, 0.5, ("ink", None, "ink", "ink", "ink", "ink", "ink", None, "ink"))
text(s, 1.5, 3.0, 10.3, 1.0, "Thank you.", 54, align=PP_ALIGN.CENTER)
text(s, 1.5, 4.2, 10.3, 1.2, [f"Live demo  ·  {LIVE}", f"Code  ·  {REPO}"], 16, "muted", align=PP_ALIGN.CENTER)
bars(s)

prs.save(OUT)
print("saved", OUT, len(prs.slides), "slides")
