"""Zero-dependency web server for the assistant (Python standard library only).

    python server.py            -> http://127.0.0.1:8080

Endpoints
  GET  /                 chat UI (ui/index.html)
  POST /api/chat         {"message", "session_id", "user_id", "role"} -> answer + sources
  POST /api/feedback     {"request_id", "rating": "up"|"down", "comment"}
  POST /api/forget       {"user_id", "session_id"?}  (right-to-erasure hook for memory)
  GET  /api/health       liveness + model + vector store checks
  GET  /api/metrics      JSON metrics and active alerts
  GET  /metrics          Prometheus text format
  GET  /dashboard        simple operations dashboard (ui/dashboard.html)

Identity note: user_id and role come from the request body so the course can demo RBAC.
In production they MUST come from your identity provider (SSO / reverse proxy headers),
never from the browser.
"""
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kit.config import ROOT, load_config
from kit.orchestrator import Assistant

CFG = load_config()
ASSISTANT = Assistant(CFG)
UI = ROOT / "ui"
MAX_BODY = 16_384


class Handler(BaseHTTPRequestHandler):
    server_version = "CourseKit/1.0"

    def _send(self, code, payload, ctype="application/json"):
        body = payload if isinstance(payload, bytes) else (
            json.dumps(payload).encode() if ctype == "application/json" else payload.encode())
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def log_message(self, fmt, *args):  # keep the console readable; telemetry has the details
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._file(UI / "index.html")
        if self.path == "/dashboard":
            return self._file(UI / "dashboard.html")
        if self.path == "/api/health":
            h = ASSISTANT.health()
            return self._send(200 if h["ok"] else 503, h)
        if self.path == "/api/metrics":
            return self._send(200, ASSISTANT.telemetry.metrics())
        if self.path == "/metrics":
            return self._send(200, ASSISTANT.telemetry.prometheus(), "text/plain")
        if self.path == "/api/config":
            return self._send(200, {"service_name": CFG["service_name"], "roles": list(CFG["roles"]),
                                    "chat_model": CFG["chat_model"]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            data = self._json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send(400, {"error": str(exc)})
        if self.path == "/api/chat":
            result = ASSISTANT.ask(str(data.get("message", "")), user_id=str(data.get("user_id", "web-user"))[:64],
                                   role=str(data.get("role", "public")), session_id=str(data.get("session_id", "default"))[:64])
            return self._send(200, result)
        if self.path == "/api/feedback":
            if data.get("rating") not in ("up", "down"):
                return self._send(400, {"error": "rating must be 'up' or 'down'"})
            ASSISTANT.telemetry.log_feedback(str(data.get("request_id", ""))[:32], data["rating"], str(data.get("comment", "")))
            return self._send(200, {"ok": True})
        if self.path == "/api/forget":
            ASSISTANT.memory.forget(str(data.get("user_id", "")), data.get("session_id"))
            return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def _file(self, path):
        if not path.exists():
            return self._send(404, {"error": "missing ui file"})
        ctype = mimetypes.guess_type(str(path))[0] or "text/html"
        self._send(200, path.read_bytes(), ctype)


if __name__ == "__main__":
    print(f"{CFG['service_name']} -> http://{CFG['host']}:{CFG['port']}   (health: /api/health, ops: /dashboard)")
    print("Health:", json.dumps(ASSISTANT.health()))
    ThreadingHTTPServer((CFG["host"], CFG["port"]), Handler).serve_forever()
