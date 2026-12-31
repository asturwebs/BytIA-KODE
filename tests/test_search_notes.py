"""search_notes against a fake QMD server on loopback (no network, no real notes)."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bytia_kode.config import _notes_url_from_config
from bytia_kode.tools.notes import SearchNotesTool, is_loopback_url


@pytest.fixture
def qmd():
    state = {"calls": [], "reply": {}, "sse": True, "status": 200, "headers": {}}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["calls"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["params"])
            body = json.dumps({"jsonrpc": "2.0", "id": 1, **state["reply"]})
            body = f"event: message\ndata: {body}\n\n" if state["sse"] else body
            self.send_response(state["status"])
            for key, value in state["headers"].items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["tool"] = SearchNotesTool(f"http://127.0.0.1:{server.server_port}/mcp")
    yield state
    server.shutdown()
    server.server_close()


def run(tool, **kwargs):
    return asyncio.run(tool.execute(**kwargs))


ROW = {"title": "Backups", "file": "infra/backup.md", "line": 7, "score": 0.9, "snippet": "7: nightly at 03:17"}


@pytest.mark.parametrize("sse", [True, False])
def test_search(qmd, sse):
    qmd["sse"] = sse
    qmd["reply"] = {"result": {"content": [], "structuredContent": {"results": [ROW]}}}
    result = run(qmd["tool"], query="when do backups run?", keywords="backup", limit=500)
    assert not result.error
    assert "infra/backup.md (line 7" in result.output and "03:17" in result.output
    call = qmd["calls"][0]
    assert call["name"] == "query"
    assert call["arguments"]["searches"] == [
        {"type": "lex", "query": "backup"},
        {"type": "vec", "query": "when do backups run?"},
    ]
    assert call["arguments"]["limit"] == 10


def test_read_a_note_and_cap_it(qmd):
    qmd["reply"] = {"result": {"content": [{"type": "resource", "resource": {"text": "x" * 50_000}}]}}
    result = run(qmd["tool"], file="infra/backup.md", from_line=-3)
    assert qmd["calls"][0] == {"name": "get", "arguments": {"file": "infra/backup.md", "fromLine": 1, "maxLines": 200}}
    assert "[truncated" in result.output and len(result.output) < 21_000


def test_nothing_asked_and_nothing_found(qmd):
    assert run(qmd["tool"], query="  ").error
    assert qmd["calls"] == []
    qmd["reply"] = {"result": {"content": [], "structuredContent": {"results": []}}}
    assert run(qmd["tool"], query="x").output == "No notes found"


def test_errors_are_reported_not_raised(qmd):
    qmd["reply"] = {"error": {"message": "bad query"}}
    assert "bad query" in run(qmd["tool"], query="x").output
    qmd["reply"] = {"result": {"content": [{"type": "text", "text": "Document not found"}], "isError": True}}
    assert run(qmd["tool"], file="no.md").error
    qmd["status"] = 500
    assert run(qmd["tool"], query="x").error


def test_does_not_follow_redirects(qmd):
    qmd["status"], qmd["headers"] = 307, {"Location": "http://example.com/"}
    assert run(qmd["tool"], query="x").error
    assert len(qmd["calls"]) == 1


def test_huge_reply_is_rejected(qmd):
    qmd["reply"] = {"result": {"content": [{"text": "x" * 2_100_000}]}}
    assert "too large" in run(qmd["tool"], query="x").output


def test_server_down():
    result = run(SearchNotesTool("http://127.0.0.1:1/mcp"), query="x")
    assert result.error and "not running" in result.output


def test_proxy_variables_are_ignored(qmd, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    qmd["reply"] = {"result": {"content": [], "structuredContent": {"results": [ROW]}}}
    assert not run(qmd["tool"], query="x").error


@pytest.mark.parametrize("url", ["http://localhost:8181/mcp", "http://127.0.0.1:8181/mcp", "http://[::1]:8181/mcp"])
def test_loopback_accepted(url):
    assert is_loopback_url(url)
    assert _notes_url_from_config({"notes": {"qmd_url": url}}) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/mcp", "https://localhost/mcp", "http://192.168.1.10/mcp", "http://0.0.0.0/mcp",
        "http://localhost.example.com/", "http://localhost@example.com/", "http://user:pw@localhost/", "file:///etc/passwd",
        "", 7, ["http://localhost/"],
    ],
)
def test_anything_else_is_refused(url):
    assert _notes_url_from_config({"notes": {"qmd_url": url}}) == ""
    if isinstance(url, str):
        with pytest.raises(ValueError):
            SearchNotesTool(url)


@pytest.mark.parametrize("data", [{}, {"notes": None}, {"notes": "x"}, {"notes": {}}])
def test_off_by_default(data):
    assert _notes_url_from_config(data) == ""


@pytest.mark.parametrize("url, present", [("", False), ("http://localhost:8181/mcp", True)])
def test_agent_only_has_it_when_configured(monkeypatch, tmp_path, url, present):
    from bytia_kode.agent import Agent
    from bytia_kode.config import AppConfig

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    config = AppConfig()
    config.notes_url = url
    agent = Agent(config)
    assert ("search_notes" in agent.tools.list_tools()) is present
