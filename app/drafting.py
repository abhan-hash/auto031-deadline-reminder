"""Reminder drafting: NVIDIA-hosted LLM (OpenAI-compatible) with a deterministic template fallback."""
import json
import re
import time
from datetime import datetime

import httpx

from . import config

SYSTEM_PROMPT = (
    "You draft short, polite assessment deadline reminder emails for a university course team. "
    "Use only the facts given. Do not invent links, grades, penalties or extensions. "
    "Keep the body under 110 words, plain text, no markdown. "
    'Reply ONLY with JSON: {"subject": "...", "body": "..."}'
)


def _fmt_due(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b %Y, %I:%M %p (IST)")


def template_draft(sub: dict, category: str, hours: float) -> dict:
    first = sub["student_name"].split()[0]
    due = _fmt_due(sub["due_at"])
    title = sub["assessment_title"]
    if category == "overdue":
        subject = f"Overdue: {title} ({sub['assessment_id']})"
        body = (
            f"Hi {first},\n\nOur records show your submission for {title} ({sub['assessment_id']}) "
            f"was due on {due} and is still pending. If you have already submitted, please ignore this "
            f"message. Otherwise, please submit as soon as possible or contact the course team if you "
            f"need support.\n\nRegards,\nAssessment Office"
        )
    else:
        when = f"in about {int(round(hours))} hours" if hours >= 1 else "within the hour"
        subject = f"Reminder: {title} is due {when}"
        body = (
            f"Hi {first},\n\nThis is a friendly reminder that {title} ({sub['assessment_id']}) "
            f"is due on {due}, {when}. Your submission is currently marked as pending. "
            f"Please make sure you upload your final work before the deadline.\n\n"
            f"Regards,\nAssessment Office"
        )
    return {"subject": subject, "body": body}


def _parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)  # reasoning models
    m = re.search(r"\{[^{}]*\"subject\"[^{}]*\}", text, re.S) or re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in LLM reply")
    obj = json.loads(m.group(0))
    if not isinstance(obj.get("subject"), str) or not isinstance(obj.get("body"), str):
        raise ValueError("LLM JSON missing subject/body")
    if not obj["subject"].strip() or len(obj["body"].strip()) < 20:
        raise ValueError("LLM draft too short")
    return {"subject": obj["subject"].strip()[:160], "body": obj["body"].strip()[:1500]}


def llm_draft(sub: dict, category: str, hours: float) -> dict:
    facts = {
        "student_first_name": sub["student_name"].split()[0],
        "assessment": f"{sub['assessment_title']} ({sub['assessment_id']})",
        "due": _fmt_due(sub["due_at"]),
        "status": "pending",
        "reminder_type": category,
        "hours_until_due": round(hours, 1),
        "sign_off": "Assessment Office",
    }
    payload = {
        "model": active_model(),
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(facts)},
        ],
        "temperature": 0.3,
        "max_tokens": 1200,
    }
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}", "Accept": "application/json"}
    r = httpx.post(f"{config.LLM_BASE_URL}/chat/completions", json=payload, headers=headers,
                   timeout=config.LLM_TIMEOUT_S)
    r.raise_for_status()
    return _parse_json(r.json()["choices"][0]["message"]["content"])


_resolved_model: str | None = None
PREFERRED = ("Llama-3.3-70B-Instruct", "Meta-Llama-3.1-8B-Instruct", "Llama-3.1-8B", "Qwen3", "Qwen2.5",
             "gpt-oss", "Instruct", "instruct")


def active_model() -> str:
    return _resolved_model or config.LLM_MODEL


def _discover_model() -> str | None:
    """If the configured model is rejected, ask the provider which chat models exist and pick one."""
    global _resolved_model
    r = httpx.get(f"{config.LLM_BASE_URL}/models", headers={"Authorization": f"Bearer {config.LLM_API_KEY}"},
                  timeout=config.LLM_TIMEOUT_S)
    r.raise_for_status()
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    ids = [i for i in ids if not any(x in i.lower() for x in ("embed", "guard", "safety", "flux", "vl", "rerank"))]
    for pref in PREFERRED:
        for i in ids:
            if pref in i:
                _resolved_model = i
                return i
    return None


def draft_reminder(sub: dict, category: str, hours: float, allow_llm: bool) -> tuple[dict, str, list[str]]:
    """Returns (draft, source, errors). source is 'llm:<model>' or 'template'."""
    errors: list[str] = []
    if allow_llm and config.llm_enabled():
        for attempt in range(1, config.LLM_MAX_ATTEMPTS + 1):
            try:
                return llm_draft(sub, category, hours), f"llm:{active_model()}", errors
            except Exception as exc:  # noqa: BLE001 - any LLM failure falls back to template
                errors.append(f"attempt {attempt}: {type(exc).__name__}: {str(exc)[:160]}")
                code = getattr(getattr(exc, "response", None), "status_code", None)
                if code in (400, 404, 410, 422) and _resolved_model is None:
                    try:
                        found = _discover_model()
                        errors.append(f"model '{config.LLM_MODEL}' rejected; switched to '{found}'")
                    except Exception as dexc:  # noqa: BLE001
                        errors.append(f"model discovery failed: {str(dexc)[:120]}")
                time.sleep(config.RETRY_BASE_DELAY_S * attempt)
    return template_draft(sub, category, hours), "template", errors
