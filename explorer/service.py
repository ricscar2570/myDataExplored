"""Loopback-only UI and JSON API. One process serializes catalog changes."""
import argparse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import RLock
import json
from pathlib import Path
import tempfile

from . import core

UI = Path(__file__).with_name("ui")
MAX_BODY = 2_000_000


def seed(db):
    if core.products(db):
        return
    with tempfile.TemporaryDirectory() as work:
        source = Path(work)/"demo.csv"
        for name, owner, categories, n in [
            ("orders", "Commerce", ["Direct", "Partner", "Retail", "Web"], 4200),
            ("support", "Customer Care", ["Billing", "Access", "Delivery"], 1280),
            ("shipments", "Logistics", ["East", "West", "Central"], 2700),
        ]:
            for day in [27, 28, 29]:
                at = datetime(2026, 6, day, 12)
                rows = [",".join(core.COLUMNS)]
                for i in range(n+10*day):
                    ts = at-timedelta(hours=i%336)
                    rows.append(f"{i+1},{ts:%Y-%m-%dT%H:%M:%SZ},{categories[i%len(categories)]},{i*37%1200+day}")
                source.write_text("\n".join(rows)+"\n")
                core.load(db, name, owner, source, len(rows)-1, f"{at:%Y-%m-%dT%H:%M:%SZ}")
            if name == "support":
                core.load(db, name, owner, source, len(rows)-1, "2026-07-01T12:00:00Z")


def handle(db, route, payload):
    if route == "/catalog":
        return core.products(db)
    if route == "/detail":
        name = payload["name"]
        return dict(runs=core.history(db, name), views=core.views(db, name))
    if route == "/query":
        return core.query(db, **payload)
    if route == "/save":
        core.save(db, **payload)
        return core.views(db, payload["name"])
    if route == "/publish":
        data = payload["csv"]
        if not isinstance(data, str) or not data.strip():
            raise ValueError("CSV required")
        with tempfile.TemporaryDirectory() as work:
            source = Path(work)/"batch.csv"
            source.write_text(data, encoding="utf-8")
            return core.load(db, payload["name"], payload["owner"], source,
                             payload["expected"], payload["as_of"])
    raise ValueError("unknown route")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        host = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == host and self.headers.get("Origin", "http://"+host) == "http://"+host

    def do_GET(self):
        if not self.local():
            return self.send(403, b"{}")
        assets = {"/": ("index.html", "text/html"), "/ui.js": ("ui.js", "text/javascript"),
                  "/ui.css": ("ui.css", "text/css"), "/sample.csv": ("sample.csv", "text/csv")}
        if self.path == "/metrics":
            with self.server.lock:
                snapshot = core.metrics(self.server.db)
            return self.send(200, snapshot.encode(), "text/plain")
        if self.path not in assets:
            return self.send(404, b"{}")
        filename, mime = assets[self.path]
        self.send(200, (UI/filename).read_bytes(), mime)

    def do_POST(self):
        if not self.local():
            return self.send(403, b"{}")
        if self.headers.get_content_type() != "application/json":
            return self.send(415, b"{}")
        try:
            n = int(self.headers.get("Content-Length", "-1"))
            if not 0 < n <= MAX_BODY:
                return self.send(413, b"{}")
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError
            with self.server.lock:
                result = handle(self.server.db, self.path, data)
            self.send(200, json.dumps(result, allow_nan=False).encode())
        except (ValueError, KeyError, TypeError, RecursionError):
            self.send(400, b'{"error":"Check name, owner, fields and UTC timestamp."}')
        except (core.duckdb.Error, OSError):
            self.send(500, b'{"error":"Storage error. Check the last published version."}')


def server(db, port=8765):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.db = db
    http.lock = RLock()
    return http


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=Path(".local/catalog.duckdb"))
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    options = parser.parse_args()
    options.db.parent.mkdir(exist_ok=True, parents=True)
    with core.connect(options.db) as db:
        if options.demo:
            seed(db)
        with server(db, options.port) as http:
            print(f"http://127.0.0.1:{http.server_port}", flush=True)
            http.serve_forever()
