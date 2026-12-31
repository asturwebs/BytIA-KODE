"""search_notes: read-only search over the operator's notes through a local QMD server.

QMD (https://github.com/tobi/qmd) indexes markdown collections that usually live OUTSIDE the
workspace, so this tool deliberately reaches past the file jail. That is why it only exists when the
operator sets `notes.qmd_url` in ~/.bytia-kode/config.yaml (agent-write-denied, T4), and why the URL
must be loopback: the model never chooses the address, only the question.
"""

from __future__ import annotations

import ipaddress
import json
import logging
from typing import Any

import httpx

from bytia_kode.tools.registry import Tool, ToolResult

logger = logging.getLogger(__name__)

_TIMEOUT = 60.0
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_OUTPUT_CHARS = 20_000
_MAX_RESULTS = 10


def is_loopback_url(url: str) -> bool:
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        return False
    if parsed.scheme != "http" or parsed.userinfo:
        return False
    if parsed.host == "localhost":
        return True
    try:
        return ipaddress.ip_address(parsed.host).is_loopback
    except ValueError:
        return False


class SearchNotesTool(Tool):
    name = "search_notes"
    description = (
        "Search the user's written notes on this machine: handoffs, past decisions and why they were taken, "
        "incidents, reports, infrastructure docs. Use it BEFORE reading a long HANDOFF or grepping .md files, "
        "for questions like 'what did we do about X' or 'why was Y decided'. Give `query` as a full question "
        "in the user's language and `keywords` with the exact names. Then pass a result's `file` to read it. "
        "Notes state what was true on their date: verify the current state before acting."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What you want to know, as a full question"},
            "keywords": {"type": "string", "description": "Exact names or terms (optional, improves precision)"},
            "file": {"type": "string", "description": "Read this note instead of searching (`file` of a result)"},
            "from_line": {"type": "integer", "description": "First line to read, with `file`", "default": 1},
            "limit": {"type": "integer", "description": "Maximum results", "default": 5},
        },
        "required": [],
    }

    def __init__(self, url: str) -> None:
        if not is_loopback_url(url):
            raise ValueError("notes.qmd_url must be an http:// loopback address")
        self._url = url

    async def execute(
        self, query: str = "", keywords: str = "", file: str = "", from_line: int = 1, limit: int = 5, **_
    ) -> ToolResult:
        try:
            if file:
                start = max(1, int(from_line))
                result = await self._call("get", {"file": file, "fromLine": start, "maxLines": 200})
                return self._as_text(result)
            searches = [
                {"type": kind, "query": text.strip()}
                for kind, text in (("lex", keywords), ("vec", query))
                if text.strip()
            ]
            if not searches:
                return ToolResult(output="Give `query`, `keywords` or `file`", error=True)
            args = {
                "searches": searches,
                "intent": (query or keywords).strip(),
                "limit": min(max(1, int(limit)), _MAX_RESULTS),
            }
            return self._as_results(await self._call("query", args))
        except httpx.ConnectError:
            return ToolResult(output="The notes server (QMD) is not running", error=True)
        except httpx.TimeoutException:
            return ToolResult(output="The notes server (QMD) took too long to answer", error=True)
        except Exception as exc:
            logger.error("search_notes error: %s", exc)
            return ToolResult(output=f"Notes search failed: {exc}", error=True)

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """One MCP tools/call. QMD's HTTP server is stateless: no handshake, no session."""
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        headers = {"Accept": "application/json, text/event-stream"}
        # trust_env=False: a proxy variable must not carry the notes off this machine.
        async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False, trust_env=False) as client:
            async with client.stream("POST", self._url, json=payload, headers=headers) as resp:
                resp.raise_for_status()
                raw = bytearray()
                async for chunk in resp.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > _MAX_RESPONSE_BYTES:
                        raise ValueError("response too large")
        text = raw.decode("utf-8")
        if not text.lstrip().startswith("{"):  # server-sent events: the reply is the last `data:` line
            data = [line[5:] for line in text.splitlines() if line.startswith("data:")]
            if not data:
                raise ValueError("empty reply")
            text = data[-1]
        message = json.loads(text)
        if "error" in message:
            raise ValueError(message["error"].get("message", "unknown error"))
        return message["result"]

    @staticmethod
    def _as_text(result: dict[str, Any]) -> ToolResult:
        parts = [
            block.get("text") or (block.get("resource") or {}).get("text") or ""
            for block in result.get("content", [])
        ]
        text = "\n".join(parts)
        if len(text) > _MAX_OUTPUT_CHARS:
            text = text[:_MAX_OUTPUT_CHARS] + "\n... [truncated: continue with from_line]"
        return ToolResult(output=text or "(empty)", error=bool(result.get("isError")))

    @classmethod
    def _as_results(cls, result: dict[str, Any]) -> ToolResult:
        rows = (result.get("structuredContent") or {}).get("results")
        if result.get("isError") or rows is None:
            return cls._as_text(result)
        if not rows:
            return ToolResult(output="No notes found")
        return ToolResult(
            output="\n\n".join(
                f"{i}. {row.get('title', '')}\n   file: {row.get('file', '')} (line {row.get('line', 1)}, "
                f"score {row.get('score', 0)})\n{row.get('snippet', '')}"
                for i, row in enumerate(rows, 1)
            )
        )
