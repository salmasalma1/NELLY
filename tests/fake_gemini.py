"""A local HTTP server that answers like Gemini's OpenAI-compatible endpoint (not a test itself; no network, no key).

Errors have Gemini's real shape: a JSON LIST holding one error object, and an invalid key is HTTP 400, not 401."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

GOOD_KEY = "AIza-fake-good-key-0000000000000000000"


class FakeGemini:
    def __init__(self):
        self.requests, self.answer, self.rules = [], '{"ok": true}', []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "body": body})
                code, out = outer._reply(self.path, self.headers.get("Authorization", ""), body)
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1beta/openai/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def error(code, message, status, reason=None):
        e = {"code": code, "message": message, "status": status}
        if reason:
            e["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]
        return code, [{"error": e}]

    def _reply(self, path, auth, body):
        if not path.endswith("/openai/chat/completions"):
            return self.error(404, "Not found", "NOT_FOUND")
        if auth != f"Bearer {GOOD_KEY}":
            return self.error(400, f"API key not valid ({auth}). Please pass a valid API key.", "INVALID_ARGUMENT",
                              "API_KEY_INVALID")
        if not str(body["model"]).replace("models/", "").startswith("gemini-"):
            return self.error(404, f"models/{body['model']} is not found", "NOT_FOUND")
        if any(m.get("content") in ("", None) for m in body["messages"]):
            return self.error(400, "Request contains an invalid argument.", "INVALID_ARGUMENT")
        for rule in self.rules:
            hit = rule(body)
            if hit:
                return hit
        choices = [] if self.answer is None else [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": self.answer}}]
        return 200, {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"], "choices": choices}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
