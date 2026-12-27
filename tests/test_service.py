"""Drive real request parsing with in-memory streams. Browser CI also uses loopback."""
from io import BytesIO
import json
from types import SimpleNamespace
from threading import RLock
import sys
import pytest
from explorer import service as s


class Socket:
    def __init__(self, data):
        self.input, self.output = BytesIO(data), bytearray()

    def makefile(self, *args):
        return self.input

    def sendall(self, data):
        self.output.extend(data)


@pytest.fixture
def http():
    with s.core.connect(":memory:") as db:
        yield SimpleNamespace(db=db, lock=RLock(), server_port=8765)


def request(http, route, payload=None, host="127.0.0.1:8765", origin="http://127.0.0.1:8765",
            content="application/json", status=200):
    body = b"" if payload is None else json.dumps(payload).encode()
    verb = "GET" if payload is None else "POST"
    sock = Socket((f"{verb} /{route} HTTP/1.1\r\nHost: {host}\r\nOrigin: {origin}\r\n"
                   f"Content-Type: {content}\r\nContent-Length: {len(body)}\r\n\r\n").encode()+body)
    s.Handler(sock, ("127.0.0.1", 2222), http)
    headers, value = bytes(sock.output).split(b"\r\n\r\n", 1)
    assert int(headers.split()[1]) == status, headers
    assert b"no-store" in headers
    return json.loads(value) if payload is not None else value


@pytest.mark.parametrize("route", ["", "ui.js", "ui.css", "sample.csv"])
def test_assets(http, route):
    assert request(http, route)


@pytest.mark.parametrize("args", [dict(host="wrong"), dict(origin="https://example.org")])
def test_local(http, args):
    request(http, "", status=403, **args)
    request(http, "catalog", {}, status=403, **args)


def test_errors(http, monkeypatch):
    request(http, "missing", status=404)
    request(http, "missing", {}, status=400)
    request(http, "save", {}, status=400)
    request(http, "publish", {"csv": ""}, status=400)
    request(http, "query", [], status=400)
    request(http, "catalog", {}, content="text/plain", status=415)
    monkeypatch.setattr(s, "MAX_BODY", 3)
    request(http, "catalog", {"bad": 1}, status=413)
    def fail(*args):
        raise OSError("private location")
    monkeypatch.setattr(s, "handle", fail)
    assert "private" not in request(http, "catalog", {}, status=500)["error"]


def test_workflow(http):
    data = dict(name="activity", owner="Data Ops", expected=4, as_of="2026-06-29T12:00:00Z",
                csv=(s.UI/"sample.csv").read_text())
    assert request(http, "publish", data)["state"] == "published"
    assert request(http, "catalog", {})[0]["active"] == 1
    query = dict(name="activity", dimension="category", metric="total", category="Direct")
    assert request(http, "query", query)["rows"] == [["Direct", 980]]
    assert request(http, "save", dict(query, title="Team view"))[0]["title"] == "Team view"
    request(http, "publish", dict(data, expected=8))
    assert request(http, "detail", {"name":"activity"})["runs"][0]["state"] == "blocked"
    assert b'mde_blocked{product="activity"} 1' in request(http, "metrics")
    request(http, "publish", data)
    assert b'mde_blocked{product="activity"} 0' in request(http, "metrics")


def test_main(monkeypatch, tmp_path):
    seen = []
    class Fake:
        def __init__(self, address, handler):
            self.server_port = address[1]

        def __enter__(self):
            return self

        def serve_forever(self):
            seen.extend(s.core.products(self.db))

        def __exit__(self, *exc):
            pass
    monkeypatch.setattr(s, "ThreadingHTTPServer", Fake)
    monkeypatch.setattr(sys, "argv", ["service", "--demo", "--db", str(tmp_path/"lab.duckdb")])
    s.main()
    assert len(seen) == 3


def test_cli(tmp_path, capsys):
    from explorer.__main__ import main
    path = ["--db", str(tmp_path/"lab.db")]
    publish = path+["publish", "daily", str(s.UI/"sample.csv"), "--owner", "Lab",
                    "--as-of", "2026-06-29T12:00:00Z", "--expected"]
    assert main(publish+["4"]) == 0
    assert main(publish+["5"]) == 2
    assert main(path+["catalog"]) == 0
    assert main(path+["history", "daily"]) == 0
    assert main(path+["query", "daily"]) == 0
    assert main(path+["metrics"]) == 0
    assert 'mde_blocked{product="daily"} 1' in capsys.readouterr().out
