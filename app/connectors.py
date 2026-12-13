"""Mock connectors. Nothing here talks to a real external system.

- MockSubmissionsConnector: stands in for an LMS / submissions API (backed by a JSON file).
- MockEmailOutbox: stands in for an email provider; it only appends to a local JSONL file.
- ProcessedEventStore: idempotency registry for repeated events.
"""
import json
import shutil
import threading
from datetime import datetime, timezone

from . import config

_lock = threading.Lock()


class ConnectorError(Exception):
    """Raised by mock connectors to simulate a failing upstream."""


def _ensure_runtime() -> None:
    config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    if not config.SUBMISSIONS_FILE.exists():
        shutil.copy(config.SEED_DIR / "submissions.json", config.SUBMISSIONS_FILE)


def reset_demo_state() -> None:
    """Restore seed data and clear outbox, idempotency registry and logs."""
    with _lock:
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy(config.SEED_DIR / "submissions.json", config.SUBMISSIONS_FILE)
        for f in (config.OUTBOX_FILE, config.PROCESSED_FILE, config.LOG_FILE):
            if f.exists():
                f.unlink()


class MockSubmissionsConnector:
    name = "mock-lms"

    def fetch_submissions(self, assessment_id: str, attempt: int, simulate_failure: str | None) -> list[dict]:
        # Failure injection for the failure/recovery tests
        if simulate_failure == "outage":
            raise ConnectorError("503 Service Unavailable from mock-lms (simulated outage)")
        if simulate_failure == "transient" and attempt < config.CONNECTOR_MAX_ATTEMPTS:
            raise ConnectorError(f"Timeout after 2s from mock-lms (simulated transient, attempt {attempt})")
        with _lock:
            _ensure_runtime()
            rows = json.loads(config.SUBMISSIONS_FILE.read_text(encoding="utf-8"))
        if assessment_id == "*":
            return rows
        return [r for r in rows if r["assessment_id"] == assessment_id]

    def mark_reminded(self, submission_ids: list[str], ts: str) -> None:
        with _lock:
            _ensure_runtime()
            rows = json.loads(config.SUBMISSIONS_FILE.read_text(encoding="utf-8"))
            for r in rows:
                if r["submission_id"] in submission_ids:
                    r["last_reminded_at"] = ts
            config.SUBMISSIONS_FILE.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    def all(self) -> list[dict]:
        with _lock:
            _ensure_runtime()
            return json.loads(config.SUBMISSIONS_FILE.read_text(encoding="utf-8"))


class MockEmailOutbox:
    name = "mock-email"

    def send(self, draft: dict, run_id: str, approved_by: str) -> dict:
        record = {
            "message_id": f"mock-{draft['draft_id']}",
            "run_id": run_id,
            "to": draft["to"],
            "subject": draft["subject"],
            "body": draft["body"],
            "approved_by": approved_by,
            "queued_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "delivery": "SIMULATED - not sent to any real recipient",
        }
        with _lock:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            with open(config.OUTBOX_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
        return record

    def all(self) -> list[dict]:
        if not config.OUTBOX_FILE.exists():
            return []
        with open(config.OUTBOX_FILE, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


class ProcessedEventStore:
    """event_id -> {status, run_id}. Status 'failed' is retryable; everything else blocks repeats."""

    BLOCKING = {"in_progress", "awaiting_approval", "completed", "no_action"}

    def _load(self) -> dict:
        if not config.PROCESSED_FILE.exists():
            return {}
        return json.loads(config.PROCESSED_FILE.read_text(encoding="utf-8"))

    def get(self, event_id: str) -> dict | None:
        with _lock:
            return self._load().get(event_id)

    def claim(self, event_id: str, run_id: str) -> tuple[bool, dict | None]:
        """Atomically claim an event. Returns (claimed, previous_record)."""
        with _lock:
            data = self._load()
            prev = data.get(event_id)
            if prev and prev["status"] in self.BLOCKING:
                return False, prev
            data[event_id] = {"status": "in_progress", "run_id": run_id,
                              "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            config.PROCESSED_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return True, prev

    def set_status(self, event_id: str, status: str) -> None:
        with _lock:
            data = self._load()
            if event_id in data:
                data[event_id]["status"] = status
                data[event_id]["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                config.PROCESSED_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


submissions_connector = MockSubmissionsConnector()
email_outbox = MockEmailOutbox()
processed_events = ProcessedEventStore()
