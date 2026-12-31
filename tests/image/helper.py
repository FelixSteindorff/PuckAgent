"""What tests/image_upgrade_check.py needs beside Puck, in one container: a language model that
does what the message says, a small website with a cookie, and a caller for Puck's web API.

    helper.py serve
    echo '["POST", "/api/...", {...}]' | helper.py call TOKEN

Standard library only."""

from __future__ import annotations

import json
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: "DO 7 shell {...} END" makes the model call that tool and answer "RESULT 7 <what came back>"
ORDER = re.compile(r"DO (\d+) (\S+) (\{.*?\}) END", re.S)


def text_of(message: dict) -> str:
    content = message.get("content") or ""
    if isinstance(content, str):
        return content
    return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))


def answer(body: dict) -> dict:
    messages = body.get("messages") or []
    asked = [i for i, m in enumerate(messages) if m["role"] == "user" and ORDER.search(text_of(m))]
    if not body.get("tools") or not asked:
        return {"role": "assistant", "content": "ok"}
    number, tool, args = ORDER.findall(text_of(messages[asked[-1]]))[-1]
    results = [m for m in messages[asked[-1] :] if m["role"] == "tool"]
    if results:
        return {"role": "assistant", "content": f"RESULT {number} {text_of(results[-1])} DONE"}
    call = {"name": tool, "arguments": args}
    calls = [{"id": f"call_{number}", "type": "function", "function": call}]
    return {"role": "assistant", "content": None, "tool_calls": calls}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        cookie = self.headers.get("Cookie") or "none"
        self._say(
            f"<title>Shop</title><h1>Shop</h1><p>Your cookie: {cookie}.</p>",
            "text/html",
            {} if cookie != "none" else {"Set-Cookie": "visit=first; Max-Age=864000; Path=/"},
        )

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message = answer(body)
        why = "tool_calls" if message.get("tool_calls") else "stop"
        self._say(
            json.dumps(
                {
                    "id": "1",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test",
                    "choices": [{"index": 0, "message": message, "finish_reason": why}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            ),
            "application/json",
            {},
        )

    def _say(self, text: str, kind: str, headers: dict[str, str]) -> None:
        raw = text.encode()
        self.send_response(200)
        for name, value in {**headers, "Content-Type": kind}.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:
        pass


def call(token: str) -> None:
    method, path, body = json.load(sys.stdin)
    request = urllib.request.Request(
        "http://app:8787" + path,
        None if body is None else json.dumps(body).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=100) as reply:
            print(json.dumps([reply.status, json.load(reply)]))
    except urllib.error.HTTPError as exc:
        print(json.dumps([exc.code, exc.read().decode(errors="replace")]))


if __name__ == "__main__":
    if sys.argv[1] == "call":
        call(sys.argv[2])
    else:
        threading.Thread(
            target=ThreadingHTTPServer(("", 80), Handler).serve_forever, daemon=True
        ).start()
        ThreadingHTTPServer(("", 9000), Handler).serve_forever()
