const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const api = async (path, opts = {}) => {
  const r = await fetch(path, {headers: {"Content-Type": "application/json"}, ...opts});
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}${r.status === 403 ? " (blocked before reaching the app)" : ""}`);
  return body;
};

const NODES = ["receive_trigger","validate_event","reject_event","check_duplicate","skip_duplicate",
  "fetch_submissions","handle_failure","classify","draft_reminders","human_approval","dispatch_mock","finalize"];

const INFO = {
  "01_normal": ["Normal event", "Manual trigger for AUTO-031 at 09:00 IST with a 48h window. Expected: two due-soon and one overdue draft, then a pause for human approval."],
  "02_invalid": ["Invalid event", "Missing event_id, a malformed assessment_id, an unparseable date, a string window and an unknown field. Expected: rejected at validate_event, nothing fetched."],
  "03_failure_outage": ["Simulated outage", "The mock LMS returns 503 on every call. Expected: 3 bounded retries with backoff, then the failure branch logs and dead-letters the event."],
  "04_failure_transient": ["Transient failure", "The mock LMS times out twice, then recovers. Expected: retried in-graph and recovered on attempt 3."],
  "05_repeat": ["Repeated event", "Re-sends the normal event with the same event_id. Expected: the idempotency check skips it. A failed event_id is the exception and may be retried."],
};

let events = [], current = null, lastRun = null;

async function loadEvents() {
  events = await api("/api/events");
  const normal = events.find((e) => e.name === "01_normal");
  if (normal) events.push({name: "05_repeat", payload: normal.payload});
  $("#eventTabs").innerHTML = events.map((e, i) =>
    `<button data-i="${i}">${esc((INFO[e.name] || [e.name])[0])}</button>`).join("");
  $("#eventTabs").onclick = (ev) => { const b = ev.target.closest("button"); if (b) selectEvent(+b.dataset.i); };
  selectEvent(0);
}

function selectEvent(i) {
  current = events[i];
  document.querySelectorAll("#eventTabs button").forEach((b, j) => b.classList.toggle("active", i === j));
  const [title, desc] = INFO[current.name] || [current.name, ""];
  $("#evTitle").textContent = title;
  $("#evDesc").textContent = desc;
  $("#evJson").value = JSON.stringify(current.payload, null, 2);
}

async function runEvent() {
  const btn = $("#runBtn"); btn.disabled = true; $("#runMsg").textContent = "Running…";
  let body = $("#evJson").value;
  try {
    const parsed = JSON.parse(body);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      parsed.use_llm = $("#useLlm").checked; body = JSON.stringify(parsed);
    }
  } catch { /* send as-is: the graph will reject and log malformed JSON */ }
  try {
    const run = await api("/api/runs", {method: "POST", body});
    $("#runMsg").textContent = "";
    await showRun(run);
    refreshAll();
  } catch (e) { $("#runMsg").textContent = "Error: " + e.message; }
  btn.disabled = false;
}

async function showRun(run) {
  lastRun = run;
  const logs = await api(`/api/logs?run_id=${encodeURIComponent(run.run_id)}`);
  const seen = {};
  for (const l of logs) {
    const s = seen[l.node] || (seen[l.node] = {n: 0, level: "INFO"});
    s.n++; if (l.level === "ERROR" || (l.level === "WARN" && s.level !== "ERROR")) s.level = l.level;
  }
  $("#runIdLbl").textContent = "run " + run.run_id;
  $("#path").innerHTML = NODES.map((n) => {
    const s = seen[n]; if (!s) return `<li>${n}</li>`;
    let cls = s.level === "ERROR" ? "err" : s.level === "WARN" ? "warn" : "on";
    if (n === "human_approval" && run.status === "awaiting_approval") cls += " wait";
    const extra = n === "fetch_submissions" ? `<em>${logs.filter((l) => l.node === n).length} attempt(s)</em>` : "";
    return `<li class="${cls}">${n}${extra}</li>`;
  }).join("");
  const sum = run.summary ? esc(JSON.stringify(run.summary)) : "";
  const errs = (run.errors || []).length && run.status === "rejected"
    ? "<br><small>" + run.errors.map(esc).join("<br>") + "</small>" : "";
  $("#outcome").innerHTML = `<span class="badge b-${esc(run.status)}">${esc(run.status)}</span> ` +
    (run.status === "awaiting_approval" ? `${run.drafts.length} draft(s) waiting. <a href="#review">Review ↓</a>` : `<small class="muted">${sum}</small>`) + errs;
  renderDecisions(run);
  renderReview(run);
}

function renderDecisions(run) {
  const rows = run.decisions || [];
  $("#decTable tbody").innerHTML = rows.length ? rows.map((d) => `<tr>
    <td>${esc(d.submission_id)}</td><td>${esc(d.student_name)}</td><td>${esc(d.due_at)}</td><td>${esc(d.hours_until_due)}</td>
    <td>${esc(d.status)}</td><td><span class="badge b-${esc(d.category)}">${esc(d.category)}</span></td><td>${esc(d.reason)}</td></tr>`).join("")
    : `<tr><td colspan="7" class="muted">This run did not reach the decision step (${esc(run.status)}).</td></tr>`;
}

function renderReview(run) {
  const box = $("#reviewBox");
  if (run.status !== "awaiting_approval") {
    if (run.review) {
      $("#reviewHint").textContent = `Run ${run.run_id} reviewed by ${run.review.reviewer || "-"}.`;
    }
    return;
  }
  $("#reviewHint").textContent = `Run ${run.run_id} is paused. Nothing is sent until you submit.`;
  box.className = "";
  box.innerHTML = `<div class="review-grid">${run.drafts.map((d) => `
    <div class="draft" data-id="${esc(d.draft_id)}">
      <div class="top"><span><span class="badge b-${esc(d.category)}">${esc(d.category)}</span> ${esc(d.submission_id)} · ${esc(d.student_name)}</span><span>${esc(d.source)}</span></div>
      <div class="small muted">To: ${esc(d.to)}</div>
      <input type="text" class="subj" value="${esc(d.subject)}">
      <textarea class="body">${esc(d.body)}</textarea>
      <div class="seg"><button data-a="approve">Approve</button><button data-a="reject" class="sel-reject">Reject</button></div>
    </div>`).join("")}</div>
    <div class="review-bar">
      <button class="btn-chip light" id="approveAll">Approve all</button>
      <input id="reviewer" placeholder="Reviewer name (required)" maxlength="60">
      <button class="btn-chip" id="submitReview">Submit decision <span>›</span></button>
    </div><p class="muted small" id="reviewMsg"></p>`;
  box.querySelectorAll(".seg").forEach((seg) => seg.onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    seg.querySelectorAll("button").forEach((x) => x.className = "");
    b.className = "sel-" + b.dataset.a;
  });
  $("#approveAll").onclick = () => box.querySelectorAll(".seg").forEach((seg) => {
    seg.children[0].className = "sel-approve"; seg.children[1].className = "";
  });
  $("#submitReview").onclick = submitReview;
}

async function submitReview() {
  const reviewer = $("#reviewer").value.trim();
  if (!reviewer) { $("#reviewMsg").textContent = "Enter a reviewer name."; return; }
  const decisions = {};
  document.querySelectorAll(".draft").forEach((el) => {
    decisions[el.dataset.id] = {
      action: el.querySelector(".sel-approve") ? "approve" : "reject",
      subject: el.querySelector(".subj").value, body: el.querySelector(".body").value,
    };
  });
  try {
    const run = await api(`/api/runs/${lastRun.run_id}/approve`, {method: "POST", body: JSON.stringify({reviewer, decisions})});
    $("#reviewBox").className = "review-empty";
    $("#reviewBox").innerHTML = `<div class="pixel-panel green small-panel"><div class="panel-inner center-text">
      <span class="badge b-completed">${esc(run.status)}</span> ${run.summary.sent_to_mock_outbox} reminder(s) written to the mock outbox. 0 real emails sent.</div></div>`;
    await showRun(run); refreshAll();
  } catch (e) { $("#reviewMsg").textContent = "Error: " + e.message; }
}

async function refreshAll() {
  const [subs, runs, outbox, logs] = await Promise.all([
    api("/api/submissions"), api("/api/runs"), api("/api/outbox"), api("/api/logs?limit=120")]);
  $("#stPending").textContent = subs.filter((s) => s.status === "pending").length;
  $("#stRuns").textContent = runs.length;
  $("#stAwait").textContent = runs.filter((r) => r.status === "awaiting_approval").length;
  $("#stSent").textContent = outbox.length;
  $("#runsTable tbody").innerHTML = runs.length ? runs.map((r) => `<tr class="click" data-id="${esc(r.run_id)}">
    <td class="mono">${esc(r.run_id)}</td><td>${esc(r.event_id || "—")}</td><td><span class="badge b-${esc(r.status)}">${esc(r.status)}</span></td>
    <td class="small muted">${esc(r.summary ? JSON.stringify(r.summary).slice(0, 120) : "")}</td><td class="small">${esc(r.started.slice(0, 19).replace("T", " "))}</td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">No runs yet.</td></tr>`;
  $("#outbox").innerHTML = outbox.length ? outbox.slice().reverse().map((m) => `<div class="item">
    <b>${esc(m.subject)}</b><br>to ${esc(m.to)} · approved by ${esc(m.approved_by)}<br><span class="lvl-WARN">${esc(m.delivery)}</span></div>`).join("")
    : `<div class="item">Empty. Approve a draft to see it here.</div>`;
  $("#logs").innerHTML = logs.slice().reverse().map((l) => `<div class="item"><span class="lvl-${esc(l.level)}">${esc(l.level)}</span>
    ${esc(l.ts.slice(11, 23))} <b>${esc(l.node)}</b> ${esc(l.message)} <span style="opacity:.6">${esc(JSON.stringify(l.data))}</span></div>`).join("")
    || `<div class="item">No log lines yet.</div>`;
}

async function loadGraph() {
  try {
    const {mermaid: src} = await api("/api/graph");
    if (window.mermaid) {
      window.mermaid.initialize({startOnLoad: false, theme: "base",
        themeVariables: {primaryColor: "#FFF6DC", primaryBorderColor: "#FA500F", lineColor: "#FA500F", fontSize: "12px"}});
      const {svg} = await window.mermaid.render("wfgraph", src);
      $("#graphBox").innerHTML = svg;
    } else { $("#graphBox").textContent = src; }
  } catch (e) { $("#graphBox").textContent = "Graph unavailable: " + e.message; }
}

$("#runsTable").onclick = async (e) => {
  const tr = e.target.closest("tr.click"); if (!tr) return;
  await showRun(await api(`/api/runs/${tr.dataset.id}`));
  $("#trigger").scrollIntoView();
};
$("#runBtn").onclick = runEvent;
$("#resetBtn").onclick = async () => {
  if (!confirm("Reset demo data? This restores seed submissions and clears the mock outbox, idempotency registry and logs.")) return;
  await api("/api/reset", {method: "POST"}); location.reload();
};

(async () => {
  const h = await api("/api/health");
  $("#llmBadge").textContent = h.llm !== "template-only" ? `${h.llm} · ${h.model}` : "Template drafting (no LLM key)";
  if (h.llm === "template-only") { $("#useLlm").checked = false; $("#useLlm").disabled = true; }
  await loadEvents(); await refreshAll(); loadGraph();
  const runs = await api("/api/runs");
  const waiting = runs.find((r) => r.status === "awaiting_approval");
  if (waiting) showRun(await api(`/api/runs/${waiting.run_id}`));
})();
