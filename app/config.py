"""Central configuration. All secrets come from environment variables, never from code."""
import os
from pathlib import Path

try:  # optional .env support for local runs
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
SEED_DIR = BASE_DIR / "data"            # read-only synthetic seed data (committed)
EVENTS_DIR = BASE_DIR / "events"        # synthetic test events (committed)
RUNTIME_DIR = Path(os.getenv("RUNTIME_DIR", BASE_DIR / "runtime"))  # mutable mock state + logs

SUBMISSIONS_FILE = RUNTIME_DIR / "submissions.json"
OUTBOX_FILE = RUNTIME_DIR / "outbox.jsonl"
PROCESSED_FILE = RUNTIME_DIR / "processed_events.json"
LOG_FILE = RUNTIME_DIR / "audit.jsonl"

# LLM (Nebius Token Factory by default; any OpenAI-compatible API). Leave key empty => template mode.
LLM_API_KEY = (os.getenv("NVIDIA_API_KEY") or os.getenv("LLM_API_KEY") or "").strip().strip("'\"").strip()
if LLM_API_KEY.lower().startswith("bearer "):
    LLM_API_KEY = LLM_API_KEY[7:].strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.tokenfactory.nebius.com/v1").rstrip("/")
LLM_PROVIDER = "nebius" if "nebius" in LLM_BASE_URL else "nvidia" if "nvidia" in LLM_BASE_URL else "openai-compatible"
LLM_MODEL = os.getenv("LLM_MODEL", "meta-llama/Llama-3.3-70B-Instruct")
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "20"))
LLM_MAX_ATTEMPTS = int(os.getenv("LLM_MAX_ATTEMPTS", "2"))
LLM_MAX_DRAFTS_PER_RUN = int(os.getenv("LLM_MAX_DRAFTS_PER_RUN", "10"))  # cost guard on public demo

# Mock connector retry policy (bounded)
CONNECTOR_MAX_ATTEMPTS = int(os.getenv("CONNECTOR_MAX_ATTEMPTS", "3"))
RETRY_BASE_DELAY_S = float(os.getenv("RETRY_BASE_DELAY_S", "0.3"))

# Decision rules
RECENT_REMINDER_HOURS = int(os.getenv("RECENT_REMINDER_HOURS", "24"))

# Optional shared secret for the webhook endpoint
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")


def llm_enabled() -> bool:
    return bool(LLM_API_KEY)
