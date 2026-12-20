#!/usr/bin/env python3
"""
Zammad stand-in for the "lite" profile of the JML lab.

Implements only the handful of Zammad REST calls the n8n workflows use, so the
lab runs in about 1 GB of RAM instead of ~4 GB. Tickets are kept in a JSON file
and shown on a simple read-only page at http://localhost:8080/.

Not a Zammad replacement: no UI for agents, no triggers (so no four-eyes
approval flow), no customers. Python standard library only.
"""
import hmac
import html
import json
import os
import re
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

API_TOKEN = os.environ.get("ZAMMAD_API_TOKEN", "")
DATA_FILE = os.environ.get("ZAMMAD_LITE_DATA", "/data/tickets.json")
PORT = int(os.environ.get("ZAMMAD_LITE_PORT", "8080"))
FIRST_NUMBER = 31001  # Zammad-like ticket numbers

_lock = threading.Lock()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    """Tickets and articles in one JSON file (good enough for a lab)."""

    def __init__(self, path):
        self.path = path
        self.data = {"tickets": [], "articles": []}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.data = json.load(fh)

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def create_ticket(self, body):
        if not isinstance(body.get("title"), str) or not body["title"].strip():
            raise ValueError("title is required")
        tid = len(self.data["tickets"]) + 1
        ticket = {
            "id": tid,
            "number": str(FIRST_NUMBER + tid),
            "title": body["title"][:250],
            "group": str(body.get("group", "")),
            "customer": str(body.get("customer_id", "")).replace("guess:", ""),
            "priority": str(body.get("priority", "2 normal")),
            "state": str(body.get("state", "new")),
            "tags": str(body.get("tags", "")),
            "created_at": now(),
        }
        self.data["tickets"].append(ticket)
        article = body.get("article")
        if isinstance(article, dict):
            self.add_article({**article, "ticket_id": tid})
        self.save()
        return ticket

    def add_article(self, body):
        tid = body.get("ticket_id")
        if not any(t["id"] == tid for t in self.data["tickets"]):
            raise LookupError("ticket not found")
        article = {
            "id": len(self.data["articles"]) + 1,
            "ticket_id": tid,
            "subject": str(body.get("subject", "")),
            "body": str(body.get("body", "")),
            "content_type": str(body.get("content_type", "text/plain")),
            "internal": bool(body.get("internal", False)),
            "created_at": now(),
        }
        self.data["articles"].append(article)
        self.save()
        return article

    def ticket(self, tid):
        return next((t for t in self.data["tickets"] if t["id"] == tid), None)


def render_index(store):
    """Read-only overview. Article bodies are shown as escaped text, never as HTML."""
    rows = []
    for t in reversed(store.data["tickets"]):
        arts = [a for a in store.data["articles"] if a["ticket_id"] == t["id"]]
        items = "".join(
            f"<details><summary>{'internal note' if a['internal'] else 'article'} - "
            f"{html.escape(a['subject'] or '')} ({a['created_at']})</summary>"
            f"<pre>{html.escape(re.sub(r'<[^>]+>', ' ', a['body']))}</pre></details>"
            for a in arts
        )
        rows.append(
            f"<section><h2>#{t['number']} {html.escape(t['title'])}</h2>"
            f"<p>{html.escape(t['group'])} &middot; {html.escape(t['priority'])} &middot; "
            f"{html.escape(t['state'])} &middot; {html.escape(t['tags'])} &middot; {t['created_at']}</p>"
            f"{items}</section>"
        )
    body = "".join(rows) or "<p>No tickets yet.</p>"
    return (
        "<!doctype html><meta charset=utf-8><title>JML lab - tickets (lite)</title>"
        "<style>body{font:15px system-ui;max-width:60rem;margin:2rem auto;padding:0 1rem}"
        "section{border:1px solid #ccc;border-radius:6px;padding:.5rem 1rem;margin:1rem 0}"
        "pre{white-space:pre-wrap;background:#f6f6f6;padding:.5rem}</style>"
        "<h1>JML lab - tickets (lite profile)</h1>"
        "<p>Zammad stand-in. Run the full profile for the real helpdesk.</p>" + body
    ).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "jml-zammad-lite/1.0"
    store = None

    def log_message(self, fmt, *args):
        sys.stdout.write(f"[zammad-lite] {self.address_string()} {fmt % args}\n")

    def _send(self, status, payload, ctype="application/json; charset=utf-8"):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        data = payload
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        header = self.headers.get("Authorization", "")
        token = header.split("token=", 1)[1] if header.startswith("Token token=") else ""
        return len(API_TOKEN) >= 24 and hmac.compare_digest(token.encode(), API_TOKEN.encode())

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 256 * 1024:
            raise ValueError("body too large")
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("JSON object expected")
        return body

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, render_index(self.store), "text/html; charset=utf-8")
        if path == "/health":
            return self._send(200, {"status": "ok"})
        if not self._authorized():
            return self._send(401, {"error": "authentication failed"})
        m = re.fullmatch(r"/api/v1/tickets/(\d+)", path)
        if m:
            t = self.store.ticket(int(m.group(1)))
            return self._send(200, t) if t else self._send(404, {"error": "not found"})
        if path == "/api/v1/users/me":
            return self._send(200, {"id": 2, "email": "n8n-automation@lab.internal"})
        return self._send(404, {"error": "not supported in the lite profile"})

    def do_POST(self):
        if not self._authorized():
            return self._send(401, {"error": "authentication failed"})
        path = urlparse(self.path).path
        try:
            body = self._json_body()
            with _lock:
                if path == "/api/v1/tickets":
                    return self._send(201, self.store.create_ticket(body))
                if path == "/api/v1/ticket_articles":
                    return self._send(201, self.store.add_article(body))
        except (ValueError, json.JSONDecodeError) as e:
            return self._send(422, {"error": str(e)})
        except LookupError as e:
            return self._send(404, {"error": str(e)})
        return self._send(404, {"error": "not supported in the lite profile"})


def main():
    if len(API_TOKEN) < 24:
        sys.exit("[zammad-lite] ZAMMAD_API_TOKEN is missing or too short.")
    Handler.store = Store(DATA_FILE)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"[zammad-lite] listening on :{PORT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
