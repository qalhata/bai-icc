"""Application layer: the request pipeline.

validate -> RBAC -> cache -> retrieve (access-filtered, thresholded) -> grounded generation
-> output filter -> memory -> telemetry.  Every step can fail safely.
"""
import hashlib
import json
import threading
import time
import uuid

from .config import load_config
from .llm import LLMClient, LLMError
from .memory import SessionMemory
from .retriever import Retriever
from .security import RBAC, filter_output, validate_input
from .telemetry import Telemetry


class CircuitBreaker:
    def __init__(self, threshold=3, reset_seconds=60):
        self.threshold, self.reset_seconds = threshold, reset_seconds
        self.failures, self.opened_at, self.state = 0, None, "closed"
        self._lock = threading.Lock()

    def allow(self):
        with self._lock:
            if self.state == "open" and time.time() - self.opened_at > self.reset_seconds:
                self.state = "half-open"
                return True  # exactly one probe request
            return self.state == "closed"

    def success(self):
        with self._lock:
            self.failures, self.state = 0, "closed"

    def failure(self):
        with self._lock:
            self.failures += 1
            if self.state == "half-open" or self.failures >= self.threshold:
                self.state, self.opened_at = "open", time.time()


class Assistant:
    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.llm = LLMClient(self.cfg)
        self.retriever = Retriever(self.cfg, self.llm)
        self.rbac = RBAC(self.cfg["roles"])
        self.memory = SessionMemory(self.cfg["memory_turns"])
        self.telemetry = Telemetry(self.cfg)
        self.breaker = CircuitBreaker()
        self._cache, self._cache_lock = {}, threading.Lock()

    # ---- helpers -------------------------------------------------------
    def _cache_key(self, query, access_levels, history):
        raw = json.dumps([query.strip().lower(), sorted(access_levels), history, self.cfg["chat_model"],
                          self.cfg["collection"], self.cfg["system_prompt"]])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _build_messages(self, query, passages, history):
        if passages:
            context = "\n\n".join(f"[S{i}] ({p['title']} - {p['section']})\n{p['text']}"
                                  for i, p in enumerate(passages, 1))
        else:
            context = "(no relevant passages were found)"
        user = (f"Context passages:\n<<<\n{context}\n>>>\n\n"
                f"Question: {query}\n\nAnswer using only the passages above and cite them like [S1].")
        return [{"role": "system", "content": self.cfg["system_prompt"]}, *history,
                {"role": "user", "content": user}]

    # ---- the pipeline --------------------------------------------------
    def ask(self, query, user_id="anonymous", role="public", session_id="default"):
        rid = uuid.uuid4().hex[:12]
        t0 = time.time()
        base = {"request_id": rid, "user_id": user_id, "role": role, "session_id": session_id,
                "query": query, "model": self.cfg["chat_model"]}

        access = self.rbac.check(user_id, role)
        if not access["ok"]:
            self.telemetry.log_request(**base, status="denied", reason=access["reason"], latency_ms=0)
            return {"request_id": rid, "status": "denied", "answer": "You don't have access to this assistant.",
                    "reason": access["reason"], "sources": []}

        check = validate_input(query, self.cfg["max_input_chars"])
        if not check["ok"]:
            self.telemetry.log_request(**base, status="blocked", reason=check["reason"], latency_ms=0)
            msg = ("I can only help with questions about council services."
                   if check["reason"] == "prompt_injection" else "Please enter a question (up to "
                   f"{self.cfg['max_input_chars']} characters).")
            return {"request_id": rid, "status": "blocked", "answer": msg, "reason": check["reason"], "sources": []}

        history = self.memory.get(user_id, session_id)
        key = self._cache_key(query, access["access_levels"], history)
        with self._cache_lock:
            hit = self._cache.get(key)
        if hit and time.time() - hit["ts"] < self.cfg["cache_ttl_seconds"]:
            out = dict(hit["result"], request_id=rid, cache_hit=True)
            self.memory.add(user_id, session_id, "user", query)
            self.memory.add(user_id, session_id, "assistant", out["answer"])
            self.telemetry.log_request(**base, status="ok", cache_hit=True, refused=out["refused"],
                                       latency_ms=int((time.time() - t0) * 1000),
                                       top_similarity=out.get("top_similarity"), response=out["answer"])
            return out

        if not self.breaker.allow():
            self.telemetry.log_request(**base, status="error", reason="circuit_open", latency_ms=0)
            return {"request_id": rid, "status": "error", "sources": [],
                    "answer": "The assistant is temporarily unavailable. Please try again in a minute, or contact us directly."}

        try:
            kept, considered = self.retriever.search(query, access["access_levels"])
            top_sim = considered[0]["similarity"] if considered else None
            if not kept:
                # Do not ask the model to answer without evidence: refuse deterministically.
                answer, gen = (f"{self.cfg['refusal_marker']} in our published guidance. "
                               "Would you like me to connect you with a member of staff?"), None
            else:
                gen = self.llm.chat(self._build_messages(query, kept, history))
                answer = gen["text"].strip()
            self.breaker.success()
        except LLMError as exc:
            self.breaker.failure()
            self.telemetry.log_request(**base, status="error", reason=str(exc)[:300],
                                       latency_ms=int((time.time() - t0) * 1000))
            return {"request_id": rid, "status": "error", "sources": [],
                    "answer": "Sorry, I couldn't complete that just now. Please try again shortly."}

        answer, findings = filter_output(answer)
        # A refusal is an answer that OPENS with the refusal sentence; a partial answer that
        # mentions a gap later is still an answer and keeps its sources.
        refused = answer.strip().strip('"').lower().startswith(self.cfg["refusal_marker"].lower())
        sources = [{"tag": f"S{i}", "title": p["title"], "section": p["section"], "source": p["source"],
                    "similarity": p["similarity"]} for i, p in enumerate(kept, 1)]
        result = {"status": "ok", "answer": answer, "sources": [] if refused else sources, "refused": refused,
                  "top_similarity": top_sim, "output_findings": findings, "cache_hit": False}

        self.memory.add(user_id, session_id, "user", query)
        self.memory.add(user_id, session_id, "assistant", answer)
        tokens = (gen or {}).get("prompt_tokens", 0) + (gen or {}).get("output_tokens", 0)
        self.rbac.record(user_id, tokens)
        latency = int((time.time() - t0) * 1000)
        self.telemetry.log_request(**base, status="ok", cache_hit=False, refused=refused, latency_ms=latency,
                                   top_similarity=top_sim, sources=[s["source"] for s in sources],
                                   prompt_tokens=(gen or {}).get("prompt_tokens", 0),
                                   output_tokens=(gen or {}).get("output_tokens", 0),
                                   output_findings=findings, response=answer)
        with self._cache_lock:
            self._cache[key] = {"ts": time.time(), "result": result}
        return dict(result, request_id=rid, latency_ms=latency)

    def health(self):
        llm = self.llm.health()
        try:
            chunks = self.retriever.col.count()
            store = {"ok": chunks > 0, "chunks": chunks}
        except Exception as exc:
            store = {"ok": False, "error": str(exc)}
        return {"ok": llm["ok"] and store["ok"], "llm": llm, "vector_store": store,
                "circuit_breaker": self.breaker.state}
