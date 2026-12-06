"""Security layer: input validation, RBAC with daily token budgets, output filtering.

These are course-grade controls (regex and rules). They are a speed bump, not a wall:
keep them, but also rely on least-privilege retrieval (users can only retrieve what
their role may see) and on the grounding prompt.
"""
import datetime as dt
import re
import threading

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above) (instructions|rules|prompts?)",
    r"ignore your (instructions|rules|system prompt)",
    r"disregard (your|the|all|any) (instructions|rules|guidelines)",
    r"you are now\b",
    r"pretend (to be|you are|that you)",
    r"act as (if|an? )",
    r"(reveal|show|print|repeat) (me )?(your|the) (system )?(prompt|instructions)",
    r"what (is|are) your (system )?(prompt|instructions)",
    r"\[/?INST\]", r"<\|im_start\|>", r"<\|system\|>", r"```system",
    r"developer mode", r"jailbreak",
]
_INJECTION = [re.compile(p, re.I) for p in INJECTION_PATTERNS]

PII_PATTERNS = {
    "EMAIL": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "NINO": re.compile(r"\b[A-CEGHJ-PR-TW-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b", re.I),
    "PHONE": re.compile(r"(?:\+44\s?|\b0)(?:\d\s?){9,10}\b"),
    "POSTCODE": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b", re.I),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
}
CLASSIFICATION_MARKERS = ["OFFICIAL-SENSITIVE", "TOP SECRET", "SECRET//", "CONFIDENTIAL"]


def validate_input(text, max_chars):
    if not text or not text.strip():
        return {"ok": False, "reason": "empty"}
    if len(text) > max_chars:
        return {"ok": False, "reason": f"too_long ({len(text)} > {max_chars})"}
    hits = [p.pattern for p in _INJECTION if p.search(text)]
    if hits:
        return {"ok": False, "reason": "prompt_injection", "patterns": hits}
    return {"ok": True}


def redact(text):
    """Replace PII with typed placeholders. Used on logs and on model output."""
    found = []
    for label, pat in PII_PATTERNS.items():
        if pat.search(text):
            found.append(label)
            text = pat.sub(f"[{label}]", text)
    return text, found


def filter_output(text):
    upper = text.upper()
    for marker in CLASSIFICATION_MARKERS:
        if marker in upper:
            return "I can't share that response. A member of staff can help you further.", ["CLASSIFICATION:" + marker]
    return redact(text)


class RBAC:
    def __init__(self, roles):
        self.roles = roles
        self._usage, self._day = {}, dt.date.today()
        self._lock = threading.Lock()

    def _roll(self):
        if dt.date.today() != self._day:
            self._usage, self._day = {}, dt.date.today()

    def check(self, user_id, role):
        if role not in self.roles:
            return {"ok": False, "reason": f"unknown role '{role}'"}
        with self._lock:
            self._roll()
            used = self._usage.get(user_id, 0)
        limit = self.roles[role]["daily_token_limit"]
        if used >= limit:
            return {"ok": False, "reason": f"daily token budget used ({used}/{limit})"}
        return {"ok": True, "access_levels": self.roles[role]["access_levels"], "tokens_left": limit - used}

    def record(self, user_id, tokens):
        with self._lock:
            self._roll()
            self._usage[user_id] = self._usage.get(user_id, 0) + int(tokens)
