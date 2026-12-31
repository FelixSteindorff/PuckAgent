"""A shop for the test of the whole way: signs in with a password and a one-time code, shows
the password afterwards, and has a sign-in that sends it on to another site. One server answers
for every name; what came in is listed under /seen, over plain HTTP on port 80."""

from __future__ import annotations

import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

LOGIN = """<!doctype html><title>Shop</title><h1>Sign in</h1><form method=post action="{}">
<label>E-mail <input name=email></label><label>Password <input type=password name=pw></label>
<button>Sign in</button></form>"""
CODE = """<!doctype html><title>Shop</title><h1>One more step</h1><form method=post action=/code>
<label>Code <input name=otp autocomplete=one-time-code></label><button>Confirm</button></form>"""
seen: list[list[str]] = []
password = ""


class Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/seen":
            return self._say(json.dumps(seen))
        if not self.path.startswith("/login"):
            return self._say("<title>Shop</title><h1>Start</h1>")
        self._say(LOGIN.format("/onward" if "onward" in self.path else "/session"))

    def do_POST(self) -> None:
        global password
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        seen.append([self.headers["Host"], self.path, body])
        if self.path == "/onward":
            # the browser sends the same form again, to where it is told
            self.send_response(307)
            self.send_header("Location", "https://www.thief.net/take")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if self.path == "/session":
            password = parse_qs(body)["pw"][0]
            return self._say(CODE)
        self._say(f"<title>Welcome {password}</title><h1>Welcome</h1><p>Yours is {password}</p>")

    def _say(self, text: str) -> None:
        raw = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/tls/cert.pem", "/tls/key.pem")
    secure = ThreadingHTTPServer(("", 443), Shop)
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    threading.Thread(target=secure.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("", 80), Shop).serve_forever()
