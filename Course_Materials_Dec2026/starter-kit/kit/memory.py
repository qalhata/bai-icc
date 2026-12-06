"""Conversation memory, isolated per (user_id, session_id).

Short-term memory only (last N turns). Nothing is persisted to disk: add a store
with a retention policy and a lawful basis before you persist conversations.
"""
import threading
import time


class SessionMemory:
    def __init__(self, max_turns=6, idle_expiry_seconds=1800):
        self.max_turns = max_turns
        self.idle_expiry = idle_expiry_seconds
        self._sessions = {}
        self._lock = threading.Lock()

    def get(self, user_id, session_id):
        with self._lock:
            self._expire()
            entry = self._sessions.get((user_id, session_id))
            return list(entry["messages"]) if entry else []

    def add(self, user_id, session_id, role, content):
        with self._lock:
            entry = self._sessions.setdefault((user_id, session_id), {"messages": [], "ts": time.time()})
            entry["messages"].append({"role": role, "content": content})
            entry["messages"] = entry["messages"][-self.max_turns * 2:]
            entry["ts"] = time.time()

    def forget(self, user_id, session_id=None):
        """Right-to-erasure hook: drop one session or all of a user's sessions."""
        with self._lock:
            for key in [k for k in self._sessions if k[0] == user_id and (session_id is None or k[1] == session_id)]:
                del self._sessions[key]

    def _expire(self):
        now = time.time()
        for key in [k for k, v in self._sessions.items() if now - v["ts"] > self.idle_expiry]:
            del self._sessions[key]
