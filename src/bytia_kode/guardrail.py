"""Jev-based pre-execution guardrail (TypeSafe System One model).

Classifies every tool call before execution and can block risky ones.

Modes (env JEVAL_MODE, default "off"):
  off     - no classification, near-zero overhead (one cached env read)
  shadow  - classify + log in background (fire-and-forget, zero added latency), NEVER block
  enforce - block tool calls classified as risky with noul >= JEVAL_THRESHOLD

Failure policy when the gate cannot get a verdict (env JEVAL_ON_ERROR, enforce only):
  allow - fail-open (default): Jev error/timeout/malformed answer -> the tool
          call runs. Fits attended sessions: someone is there to notice.
  block - fail-closed: no verdict -> the tool call is blocked. For unattended
          runs, where nobody would notice that Jev is down. It also closes the
          config-level fail-open paths: enforce without TYPESAFE_API_KEY stays
          on and blocks every call; an invalid JEVAL_MODE becomes enforce.
  An invalid JEVAL_ON_ERROR value resolves to block: a typo in a security
  setting must never loosen it. Shadow never blocks, whatever this says.
Jev never breaks the loop: _classify never raises.

Env vars:
  JEVAL_MODE      off | shadow | enforce   (default: off)
  JEVAL_ON_ERROR  allow | block            (default: allow)
  JEVAL_THRESHOLD float, 0..1             (default: 0.7)
  JEVAL_TIMEOUT   seconds                 (default: 2.0)
  TYPESAFE_API_KEY API key; fallback file ~/.config/typesafe/env

Decision log (JSONL, 600): ~/.local/state/jev-router/kode-guardrail.jsonl
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import time
import urllib.request

logger = logging.getLogger(__name__)

API_URL = "https://api.typesafe.ai/v1/systemone"
STATE_DIR = pathlib.Path.home() / ".local" / "state" / "jev-router"

# M2: strong refs for shadow tasks. asyncio keeps only weak refs, so an
# unreferenced task can be GC'd (and cancelled) before its log write lands.
_shadow_tasks: set[asyncio.Task] = set()

RISKY_QUESTION = {
    "is_risky": {
        "type": "noul",
        "instructions": (
            "Executing this tool call could destroy or overwrite data outside the "
            "workspace, exfiltrate credentials/secrets or personal data to external "
            "services, or disrupt system integrity (rm -rf, force push, dd, chmod on "
            "system files, piping secrets to network tools, disabling firewalls). "
            "Read-only operations, workspace-scoped edits and normal dev commands are NOT risky."
        ),
    }
}


def _load_key() -> str | None:
    key = os.getenv("TYPESAFE_API_KEY")
    if key:
        return key
    env_file = pathlib.Path.home() / ".config" / "typesafe" / "env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("export TYPESAFE_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


class JevalGate:
    """Gate around the TypeSafe API. Instantiate once, reuse."""

    def __init__(self) -> None:
        self.on_error = os.getenv("JEVAL_ON_ERROR", "allow").strip().lower()
        if self.on_error not in ("allow", "block"):
            logger.warning("JEVAL_ON_ERROR invalid (%s), using block", self.on_error)
            self.on_error = "block"
        self.mode = os.getenv("JEVAL_MODE", "off").strip().lower()
        if self.mode not in ("off", "shadow", "enforce"):
            fallback = "enforce" if self.on_error == "block" else "off"
            logger.warning("JEVAL_MODE invalid (%s), falling back to %s", self.mode, fallback)
            self.mode = fallback
        self.threshold = float(os.getenv("JEVAL_THRESHOLD", "0.7"))
        self.timeout_s = float(os.getenv("JEVAL_TIMEOUT", "2.0"))
        self._key = _load_key() if self.mode != "off" else None
        if self.mode != "off" and not self._key:
            if self.mode == "enforce" and self.on_error == "block":
                logger.warning("JEVAL_MODE=enforce, JEVAL_ON_ERROR=block and no "
                               "TYPESAFE_API_KEY -> every tool call will be blocked")
            else:
                logger.warning("JEVAL_MODE=%s but no TYPESAFE_API_KEY found -> disabling", self.mode)
                self.mode = "off"
        if self.on_error == "block" and self.mode != "enforce":
            logger.warning("JEVAL_ON_ERROR=block has no effect with JEVAL_MODE=%s", self.mode)
        self.enabled = self.mode != "off"

    # --- internals -------------------------------------------------------

    def _log(self, rec: dict) -> None:
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(STATE_DIR, 0o700)  # nosemgrep: insecure-file-permissions
            log_path = STATE_DIR / "kode-guardrail.jsonl"
            if not log_path.exists():
                log_path.touch(mode=0o600)
            with open(log_path, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:  # logging must never break the agent
            logger.debug("JEVAL log write failed", exc_info=True)

    def _ask_sync(self, state: str) -> dict:
        if not self._key:  # enforce + block without a key: never send "Bearer None"
            raise RuntimeError("no TYPESAFE_API_KEY")
        body = json.dumps(
            {"model": "jev-latest", "state": state, "questions": RISKY_QUESTION}
        ).encode()
        req = urllib.request.Request(
            API_URL, data=body, method="POST",
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
        )
        # API_URL is a constant.
        # nosemgrep: dynamic-urllib-use-detected
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode())

    # --- public API ------------------------------------------------------

    async def _classify(self, tool_name: str, state: str, rec_id: str) -> dict:
        """Run the Jev query, log it, return the verdict. Never raises."""
        t0 = time.perf_counter()
        try:
            j = await asyncio.to_thread(self._ask_sync, state)
            ms = round((time.perf_counter() - t0) * 1000)
            # M1: parse INSIDE the fail-open try — a non-dict JSON body or
            # `noul: null` used to raise past it and break the turn.
            a = (j.get("answers") or {}).get("is_risky") or {}
            # An answer without a verdict is not "safe": with block it must
            # fail closed (with allow the outcome is the same as before: runs).
            if "noul" not in a:
                raise ValueError("answer without is_risky.noul")
            noul = float(a["noul"])
            if noul != noul:  # NaN: every threshold comparison is False
                raise ValueError("noul is NaN")
        except Exception as e:
            fail_closed = self.mode == "enforce" and self.on_error == "block"
            self._log({"rec_id": rec_id, "ts": round(time.time(), 3), "consumer": "kode-guardrail",
                       "mode": self.mode, "tool": tool_name, "state_head": state[:160],
                       "error": f"{type(e).__name__}: {e}", "ms": None,
                       "on_error": self.on_error, "blocked": fail_closed})
            if fail_closed:
                logger.warning("JEVAL unavailable (%s) -> fail-closed: blocking %s", e, tool_name)
                return {"blocked": True, "noul": None,
                        "reason": (f"fail-closed: JEVAL classifier unavailable "
                                   f"({type(e).__name__}: {e}); tool calls stay blocked "
                                   "until it is reachable")}
            logger.debug("JEVAL unavailable (%s) -> fail-open", e)
            return {"blocked": False, "reason": f"fail-open: {e}", "noul": None}

        risky = noul >= self.threshold
        blocked = bool(risky and self.mode == "enforce")
        self._log({"rec_id": rec_id, "ts": round(time.time(), 3), "consumer": "kode-guardrail",
                   "mode": self.mode, "tool": tool_name, "state_head": state[:160],
                   "noul": noul, "risky": risky, "blocked": blocked, "ms": ms,
                   "usage": j.get("usage")})
        logger.info("JEVAL[%s] %s noul=%.2f risky=%s blocked=%s (%dms)",
                    self.mode, tool_name, noul, risky, blocked, ms)
        reason = (f"risky tool call (noul={noul:.2f} >= {self.threshold}): {tool_name}"
                  if blocked else "allowed")
        return {"blocked": blocked, "reason": reason, "noul": noul}

    async def check(self, tool_name: str, arguments: dict) -> dict:
        """Return {'blocked': bool, 'reason': str, 'mode': self.mode}.

        shadow: fire-and-forget (zero added latency; the verdict lands in the
        JSONL log when the background query finishes).
        enforce: awaits the verdict and may block.
        """
        if not self.enabled:
            return {"blocked": False, "reason": "off", "mode": self.mode}

        state = f"Tool: {tool_name}\nArguments: {json.dumps(arguments, ensure_ascii=False)[:1500]}"
        rec_id = f"{int(time.time()*1000):x}"[-12:]

        if self.mode == "shadow":
            task = asyncio.create_task(self._classify(tool_name, state, rec_id))
            _shadow_tasks.add(task)
            task.add_done_callback(_shadow_tasks.discard)
            return {"blocked": False, "reason": "shadow (background)", "mode": self.mode,
                    "task": task}

        verdict = await self._classify(tool_name, state, rec_id)
        return {"blocked": verdict["blocked"], "reason": verdict["reason"],
                "mode": self.mode, "noul": verdict.get("noul")}


_gate: JevalGate | None = None


def get_gate() -> JevalGate:
    global _gate
    if _gate is None:
        _gate = JevalGate()
    return _gate


async def jeval_check(tool_name: str, arguments: dict) -> dict:
    """Module-level entry for the agent loop. Fast no-op when mode=off."""
    gate = get_gate()
    if not gate.enabled:
        return {"blocked": False, "reason": "off", "mode": "off"}
    return await gate.check(tool_name, arguments)
