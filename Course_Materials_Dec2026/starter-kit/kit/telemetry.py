"""Structured, PII-redacted telemetry: one JSON line per request, plus feedback.

Feeds three monitoring layers: infrastructure (health), application (latency,
errors, tokens, cache) and AI quality (refusals, low-similarity retrievals, feedback).
"""
import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone

from .security import redact


class Telemetry:
    def __init__(self, cfg, window=1000):
        self.cfg = cfg
        self.recent = deque(maxlen=window)
        self.feedback = deque(maxlen=window)
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(cfg["log_path"]), exist_ok=True)

    def _write(self, path, record):
        with self._lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def log_request(self, **fields):
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}
        if "query" in record:
            record["query"], record["query_pii"] = redact(record["query"])
        if "response" in record:
            record["response"], _ = redact(record["response"])
        self._write(self.cfg["log_path"], record)
        with self._lock:
            self.recent.append(record)
        return record

    def log_feedback(self, request_id, rating, comment=""):
        comment, _ = redact(comment or "")
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "request_id": request_id, "rating": rating, "comment": comment[:500]}
        self._write(self.cfg["feedback_path"], record)
        with self._lock:
            self.feedback.append(record)
        return record

    def metrics(self):
        with self._lock:
            rows = list(self.recent)
            fb = list(self.feedback)
        n = len(rows)
        if n == 0:
            return {"requests": 0}
        lat = sorted(r.get("latency_ms", 0) for r in rows if r.get("status") == "ok")

        def pct(p):
            if not lat:
                return 0
            return lat[max(0, -(-p * len(lat) // 100) - 1)]  # nearest-rank

        status = {}
        for r in rows:
            status[r.get("status", "?")] = status.get(r.get("status", "?"), 0) + 1
        ok = status.get("ok", 0)
        neg = sum(1 for f in fb if f["rating"] == "down")
        m = {
            "requests": n,
            "status_counts": status,
            "error_rate": round(status.get("error", 0) / n, 3),
            "blocked_rate": round(status.get("blocked", 0) / n, 3),
            "p50_latency_ms": pct(50), "p95_latency_ms": pct(95),
            "refusal_rate": round(sum(1 for r in rows if r.get("refused")) / ok, 3) if ok else 0,
            "cache_hit_rate": round(sum(1 for r in rows if r.get("cache_hit")) / ok, 3) if ok else 0,
            "avg_top_similarity": round(sum(r.get("top_similarity") or 0 for r in rows if r.get("status") == "ok") / ok, 3) if ok else 0,
            "tokens_total": sum((r.get("prompt_tokens") or 0) + (r.get("output_tokens") or 0) for r in rows),
            "feedback": {"up": sum(1 for f in fb if f["rating"] == "up"), "down": neg},
            "negative_feedback_rate": round(neg / len(fb), 3) if fb else 0,
            "window_requests": n,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        t = self.cfg["alert_thresholds"]
        alerts = []
        if m["p95_latency_ms"] > t["p95_latency_ms"]:
            alerts.append(f"p95 latency {m['p95_latency_ms']}ms > {t['p95_latency_ms']}ms")
        if m["error_rate"] > t["error_rate"]:
            alerts.append(f"error rate {m['error_rate']:.0%} > {t['error_rate']:.0%}")
        if ok >= 10 and m["refusal_rate"] > t["refusal_rate"]:
            alerts.append(f"refusal rate {m['refusal_rate']:.0%} > {t['refusal_rate']:.0%} (knowledge gap or retrieval drift)")
        if len(fb) >= 5 and m["negative_feedback_rate"] > t["negative_feedback_rate"]:
            alerts.append(f"negative feedback {m['negative_feedback_rate']:.0%} > {t['negative_feedback_rate']:.0%}")
        m["alerts"] = alerts
        return m

    def prometheus(self):
        m = self.metrics()
        lines = []
        for key in ("requests", "error_rate", "blocked_rate", "p50_latency_ms", "p95_latency_ms",
                    "refusal_rate", "cache_hit_rate", "avg_top_similarity", "tokens_total", "negative_feedback_rate"):
            if key in m:
                lines.append(f"kit_{key} {m[key]}")
        lines.append(f"kit_active_alerts {len(m.get('alerts', []))}")
        return "\n".join(lines) + "\n"
