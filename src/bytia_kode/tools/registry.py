"""Tool registry and base tool definitions."""
from __future__ import annotations

import asyncio
import difflib
import ipaddress
import logging
import os
import re
import shlex
import shutil
import socket
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from bytia_kode.providers.client import ToolDef

logger = logging.getLogger(__name__)

# --- Workspace policy (AST-26) ---------------------------------------------
# Three modes, one jail. The mode decides WHO is jailed to
# workspace ∪ trusted_paths:
#
#   confined   — file tools AND bash (workdir + path-like argv tokens)
#   permissive — file tools jailed, bash free (the historical behaviour,
#                now an explicit, documented choice instead of an accident)
#   open       — nothing is jailed
#
# IMPORTANT: this is an INTENTION POLICY, not a kernel sandbox. It refuses
# what the agent *asks for by name*; it cannot contain a binary that walks
# outside on its own (git reading ~/.gitconfig, rg its config file, a file
# inside the workspace symlinked to outside). No namespaces/chroot here by
# design (AST-26 scope).
#
# trusted_paths is the precision valve OUT of the jail (operator-declared in
# ~/.bytia-kode/config.yaml). Do not confuse it with the agent-self-write
# denylist in _agent_write_denied_paths (AST-15 T4): that list stays active
# in ALL modes — trusted_paths grants access, the denylist then keeps agent
# WRITEs off the agent's own persistence surface, file tools AND bash alike
# (bash via _validate_argv_agent_writes, AST-27 H1: write-family binaries
# only — reads like `cat config.yaml` stay legitimate).
_TRUSTED_PATHS: list[Path] = []
_WORKSPACE_ROOT: Path | None = None

WORKSPACE_MODES = ("confined", "permissive", "open")
_workspace_mode: str = "permissive"

_MODE_HINTS = {
    "confined": "file tools AND bash are jailed",
    "permissive": "file tools are jailed, bash is free",
    "open": "nothing is jailed",
}


def set_trusted_paths(paths: list[Path]) -> None:
    """Add trusted directories that file tools (and confined bash) can access
    beyond the workspace.

    Used to allow the agent to write to its own data directory (e.g.
    ~/.bytia-kode/) regardless of the current working directory, and to wire
    the operator's workspace.trusted_paths valve from config (AST-26).
    Idempotent: re-declaring an already-trusted path is a no-op, so repeated
    Agent construction cannot grow the list with duplicates.
    """
    for p in paths:
        resolved = p.expanduser().resolve()
        if resolved not in _TRUSTED_PATHS:
            _TRUSTED_PATHS.append(resolved)


def set_workspace_root(root: Path) -> None:
    """Set the project workspace root for path validation.

    Called once at startup with the resolved project directory.
    Falls back to Path.cwd() if never called.
    """
    global _WORKSPACE_ROOT
    _WORKSPACE_ROOT = root.resolve()


def set_workspace_mode(mode: str) -> None:
    """Set the workspace jail mode (AST-26): 'confined' | 'permissive' | 'open'.

    Session-scoped by design: switching here changes the live process only.
    The persistent source is workspace.mode in ~/.bytia-kode/config.yaml,
    which the operator owns (the path is agent-write-denied, see T4).
    """
    global _workspace_mode
    if mode not in WORKSPACE_MODES:
        raise ValueError(
            f"Unknown workspace mode: {mode!r}. Valid modes: {', '.join(WORKSPACE_MODES)}."
        )
    _workspace_mode = mode


def get_workspace_mode() -> str:
    return _workspace_mode


def snapshot_workspace_policy() -> dict:
    """Snapshot mutable del jail (mode, root y trusted) para save/restore."""
    return {
        "mode": _workspace_mode,
        "workspace": _WORKSPACE_ROOT,
        "trusted": list(_TRUSTED_PATHS),
    }


def restore_workspace_policy(state: dict) -> None:
    """Restaura el snapshot; pensado para el save/restore del orquestador."""
    global _WORKSPACE_ROOT, _workspace_mode
    _TRUSTED_PATHS[:] = list(state["trusted"])
    _WORKSPACE_ROOT = state["workspace"]
    _workspace_mode = state["mode"]


def replace_trusted_paths(paths: list[Path]) -> None:
    """Reemplaza la lista de trusted paths (no aditivo, a diferencia de set_trusted_paths)."""
    _TRUSTED_PATHS[:] = [p.expanduser().resolve() for p in paths]


def workspace_policy_state() -> dict:
    """Snapshot of the live jail policy for the system prompt and the TUI."""
    return {
        "mode": _workspace_mode,
        "workspace": str(_WORKSPACE_ROOT or Path.cwd().resolve()),
        "trusted": [str(p) for p in _TRUSTED_PATHS],
    }


def _path_inside_jail(resolved: Path) -> bool:
    workspace = _WORKSPACE_ROOT or Path.cwd().resolve()
    if workspace == resolved or workspace in resolved.parents:
        return True
    return any(t == resolved or t in resolved.parents for t in _TRUSTED_PATHS)


def _escape_error(what: str, path: str) -> PermissionError:
    """Actionable escape error (AST-26): name the active mode and the exits.

    The session that motivated this (tui_32e522c5) failed with a bare
    "path escapes workspace" while bash read the same file fine — the agent
    had no way to know why or what to ask for. Every block now carries the
    mode, the jail boundaries and the two remedies.
    """
    state = workspace_policy_state()
    trusted = ", ".join(state["trusted"]) or "(none)"
    return PermissionError(
        f"Security violation: {what} escapes the workspace "
        f"(workspace mode: {state['mode']} — {_MODE_HINTS[state['mode']]}): {path}\n"
        f"  workspace: {state['workspace']}\n"
        f"  trusted: {trusted}\n"
        f"Exits: ask the user to add the path to workspace.trusted_paths in "
        f"~/.bytia-kode/config.yaml, or to switch the workspace mode with "
        f"/workspace in the TUI (permissive frees bash; open frees everything)."
    )

# Default allowlist for the bash tool.
#
# AST-14 O1-A (approved by the owner, 2026-09-27): python, python3, pip, pip3,
# uv, ssh, scp, wsl, curl and wget were REMOVED — with them on the list the
# tool amounted to RCE/exfiltration by design (reports/SECURITY-bytia-security.md §T1).
# EXTRA_BINARIES (config.py, merged in _load_allowed_binaries below) remains the
# operator's MANUAL valve to deliberately restore a binary; interpreter-style
# binaries restored that way still cannot run `-c`/`-m` payloads, nor
# inline-program flags (AST-18 F1: the `-e` family), nor bare awk programs
# (AST-19 F2: positional program text)
# (see _INTERPRETER_BINARIES in _validate_argv_safety).
_DEFAULT_BINARIES = {
    "ls", "pwd", "echo", "git", "grep", "find", "mkdir", "rmdir", "touch",
    "mv", "cp", "rm", "wc", "date", "chmod", "df", "du", "head", "tail",
    "rg", "bat", "eza", "tokei", "shellcheck",
}

# Binaries that interpret code passed as arguments. Even if an operator
# re-enables one via EXTRA_BINARIES, execution flags (`-c`/`-m` and the
# inline-program family below) stay rejected.
_INTERPRETER_BINARIES = {
    "python", "python3", "python3.10", "python3.11", "python3.12", "python3.13",
    "perl", "ruby", "node", "nodejs", "php", "lua", "tclsh", "Rscript",
    "bash", "sh", "zsh", "dash", "ash", "awk", "gawk",
}

# AST-18 F1: inline-program flags. A short flag (or bundle) containing 'e'/'E'
# makes the interpreter execute the NEXT argument as code — perl/ruby/node/lua/
# Rscript/awk `-e`, perl `-E`/`-ne`/`-we`/`-pe`. A few interpreters spell it
# without 'e' (php `-r`, node `-p`) and node also takes long forms
# (`--eval`, `--print`); gawk's long form of `-e` is `--source` (AST-19 F2:
# the `--source=<code>` variant travels in a single token, so it never
# becomes a positional argument for _awk_positional_program to catch).
# Deliberately fail-closed on the bundle match:
# `sh -e` (errexit) and `python -E` (env isolation) are rejected too — a false
# positive costs the caller a different flag, a false negative costs arbitrary
# code execution. Long flags match by exact name so `--version`, `--vanilla`
# or `--inspect` (which contains an 'e') keep passing.
_INLINE_FLAG_CHARS = frozenset("eE")
_INLINE_FLAGS_BY_BINARY: dict[str, frozenset[str]] = {
    "php": frozenset({"-r"}),
    "node": frozenset({"-p"}),
    "nodejs": frozenset({"-p"}),
}
_LONG_INLINE_FLAGS = frozenset({"--eval", "--print", "--source"})


def _is_inline_program_flag(base: str, arg: str) -> bool:
    """True if `arg` is a flag that makes interpreter `base` run code passed
    as an argument (AST-18 F1)."""
    if arg.startswith("--"):
        return arg.split("=", 1)[0] in _LONG_INLINE_FLAGS
    if not arg.startswith("-") or len(arg) < 2:
        return False
    if arg in _INLINE_FLAGS_BY_BINARY.get(base, frozenset()):
        return True
    return any(ch in _INLINE_FLAG_CHARS for ch in arg[1:])

# AST-19 F2: awk/gawk take the PROGRAM as a bare positional argument
# (`awk 'BEGIN{system("id")}'`) — no flag involved, so the flag branch in
# _validate_argv_safety cannot see it. Design choice: fail-closed option A —
# reject positional program text and require `-f <file>`/`--file=<file>`,
# where the file is written through the audited file tools. Option B
# (screening the program text for `system(`/`getline`/`|`) was rejected:
# the patterns are evadable (whitespace between tokens, gawk `--source=`)
# and POSIX awk argument grammar (bundled `-fprog.awk`, `-F:`, GNU argument
# permutation) makes "which token is the program" ambiguous — the only
# robust boundary is "the program never rides argv". Awk is not in the
# default allowlist, so this only constrains operator-reintroduced awk.
_AWK_BINARIES = frozenset({"awk", "gawk"})
# Flags whose value arrives as the NEXT argv token (`-v x=1`, `-F :`); without
# consuming it here, the value itself would read as a positional program.
_AWK_VALUE_FLAGS = frozenset({"-v", "-F", "-W", "--assign", "--field-separator"})


def _awk_positional_program(argv: list[str]) -> str | None:
    """First argv token awk/gawk would run as PROGRAM TEXT (AST-19 F2), or None.

    Tokens after a `-f`/`--file` program file are assignments/input files,
    not programs (POSIX awk). Operands seen BEFORE any `-f` count as program
    text: GNU awk may permute arguments, so a trailing `-f` cannot
    retroactively defuse a leading positional program.
    """
    has_progfile = False
    expect_value = False
    for arg in argv[1:]:
        if expect_value:
            expect_value = False  # value of -f/-v/-F/... — not a program
            continue
        if len(arg) > 1 and arg.startswith("-"):
            if arg.startswith("-f") or arg.split("=", 1)[0] == "--file":
                # '-f prog.awk', '-fprog.awk', '--file=prog.awk', ...
                has_progfile = True
                if "=" not in arg and arg in ("-f", "--file"):
                    expect_value = True
                continue
            if arg.split("=", 1)[0] in _AWK_VALUE_FLAGS:
                expect_value = True
                continue
            continue  # any other flag (the '-e' family is rejected by F1)
        if not has_progfile:
            return arg  # awk would execute this token as the program
    return None

# Where resolved binaries must live (T1-8: a malicious repo committing ./git
# must not survive resolution even though its basename passes the allowlist).
_SYSTEM_BIN_DIRS = (Path("/usr/bin"), Path("/usr/local/bin"))


def _is_root_controlled(path: Path, stat=None) -> bool:
    """True when root owns `path` and every directory above it, and none of
    them is writable by group or others — so no unprivileged process can
    plant, swap or re-point what lives there. `path` must already be
    resolved (no symlink components left). `stat` is injectable for tests.

    Only uid and mode bits are read. POSIX ACLs that grant write show up in
    the group bits (the ACL mask), so they are refused too; capabilities
    such as CAP_DAC_OVERRIDE and NFSv4 ACLs are not visible here."""
    stat = stat or os.stat
    try:
        for part in (path, *path.parents):
            st = stat(part)
            if st.st_uid != 0 or st.st_mode & 0o022:
                return False
    except OSError:
        return False
    return True


def _system_search_path() -> str:
    """The PATH entries that are system bin dirs controlled by root, in the
    user's PATH order (so /usr/local/bin vs /usr/bin precedence is kept).
    Entries that cannot be resolved (e.g. a symlink loop) are skipped."""
    system_dirs = {d.resolve() for d in _SYSTEM_BIN_DIRS}
    entries: list[str] = []
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not entry:
            continue
        try:
            resolved = Path(entry).resolve()
        except (OSError, RuntimeError):
            continue
        if (
            resolved in system_dirs
            and str(resolved) not in entries
            and _is_root_controlled(resolved)
        ):
            entries.append(str(resolved))
    return os.pathsep.join(entries)


def _resolve_system_binary(name: str) -> Path:
    """Resolve argv[0] to the system binary to execute, or refuse (T1-8).

    Threat model: a malicious repo the agent works in, with the agent running
    as an unprivileged user. As root this layer cannot hold (root can rewrite
    /usr/bin itself). Rules, all required:

    1. Lookup. A bare name is searched only in the PATH entries that are
       system bin dirs (/usr/bin, /usr/local/bin) controlled by root, so a
       shim or a repo directory earlier in PATH can neither hijack nor block
       it; with no such entry nothing is searched. A name with a slash
       ('./ls', '/usr/bin/ls') is taken as given and, once directory
       symlinks are resolved, must sit directly in a system bin dir: a
       committed symlink named after an allowed binary
       ('./ls -> /usr/bin/python3') used to pass because only the final
       target was checked.
    2. Ownership. Root must control the directory holding that entry and the
       final target, each with every directory above it (owner root, no
       group/other write). Otherwise the agent could plant the binary itself,
       e.g. `cp /usr/bin/python3 /usr/local/bin/ls` where the user owns
       /usr/local/bin. A system bin dir that group or others can write is
       therefore never used: on such a system bash runs nothing from it, by
       design. This rule also admits distros that point /usr/bin entries
       elsewhere (Ubuntu 26.04: /usr/bin/ls ->
       /usr/lib/cargo/bin/coreutils/ls).
    3. The final target is not inside the workspace.

    The caller executes the resolved target, so what was checked is what
    runs (no second symlink walk at exec time). Consequence: a multicall
    binary reached through a symlink (busybox style) would see its own name;
    per-utility hardlinks (Ubuntu 26.04) work. Not covered: a symlink chain
    that root itself routed through a user-writable directory — the user
    could re-point that hop, before the check, to another root-controlled
    binary.

    Raises PermissionError with the user-facing policy message.
    """
    search = _system_search_path()
    # path="" already means "search nothing" in CPython; the guard keeps it
    # explicit so a missing system dir can never fall back to the full PATH.
    found = shutil.which(name, path=search) if (search or os.sep in name) else None
    if found is None:
        if os.sep in name:
            raise PermissionError(
                f"Security policy violation: '{name}' is not an executable "
                f"file. Paths are not resolved against the workdir and only "
                f"binaries in /usr/bin or /usr/local/bin run: call system "
                f"binaries by name."
            )
        hidden = shutil.which(
            name, path=os.pathsep.join(str(d) for d in _SYSTEM_BIN_DIRS)
        )
        if hidden is not None:
            raise PermissionError(
                f"Security policy violation: binary '{name}' is at '{hidden}', "
                f"but that directory is not on PATH or root does not control "
                f"it end to end (owner root, no group/other write). Only "
                f"system binaries are executed."
            )
        raise PermissionError(
            f"Security policy violation: binary '{name}' not found in "
            f"/usr/bin or /usr/local/bin. Only system binaries are executed."
        )
    system_dirs = tuple(d.resolve() for d in _SYSTEM_BIN_DIRS)
    try:
        entry_dir = Path(found).parent.resolve()
        target = Path(found).resolve()
    except (OSError, RuntimeError) as exc:
        raise PermissionError(
            f"Security policy violation: '{name}' could not be resolved "
            f"({exc.__class__.__name__}). Only system binaries are executed."
        ) from exc
    if entry_dir not in system_dirs:
        raise PermissionError(
            f"Security policy violation: '{name}' is in '{entry_dir}', "
            f"outside /usr/bin and /usr/local/bin. Call system binaries by "
            f"name. Only system binaries are executed."
        )
    workspace = _WORKSPACE_ROOT or Path.cwd().resolve()
    if target.is_relative_to(workspace):
        raise PermissionError(
            f"Security policy violation: '{name}' resolves to '{target}', "
            f"inside the workspace. Only system binaries are executed."
        )
    if not (_is_root_controlled(entry_dir) and _is_root_controlled(target)):
        raise PermissionError(
            f"Security policy violation: '{name}' resolves to '{target}', and "
            f"root does not control it end to end (owner root and no "
            f"group/other write on the file, on '{entry_dir}' and on every "
            f"directory above them). Only system binaries are executed."
        )
    return target


def _load_allowed_binaries() -> set[str]:
    try:
        from bytia_kode.config import load_config
        config = load_config()
        return _DEFAULT_BINARIES | config.extra_binaries
    except Exception:
        logger.warning("Failed to load EXTRA_BINARIES from config, using defaults only")
        return _DEFAULT_BINARIES


_ALLOWED_BINARIES = _load_allowed_binaries()


class ToolResult(BaseModel):
    output: str
    error: bool = False


class Tool:
    """Base tool definition."""

    name: str = ""
    description: str = ""
    parameters: dict = {}

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if not cls.name:
            cls.name = cls.__name__.lower().replace("tool", "")

    def to_tool_def(self) -> ToolDef:
        return ToolDef(function={
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        })

    async def execute(self, **kwargs) -> ToolResult:
        raise NotImplementedError


def _resolve_workspace_path(path: str, base: Path | None = None) -> Path:
    """Resolve `path` under the workspace jail, honouring the AST-26 mode.

    Relative paths anchor to `base` when given (bash resolves argv tokens
    against the effective workdir) and to the workspace root otherwise.
    `open` mode returns the resolved path unchecked; `confined`/`permissive`
    require workspace ∪ trusted_paths membership. Path.resolve() runs in both
    cases, so symlink hops are canonicalized before the containment check.
    """
    workspace = base or (_WORKSPACE_ROOT or Path.cwd().resolve())
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = workspace / candidate
    resolved = candidate.resolve()
    if _workspace_mode == "open" or _path_inside_jail(resolved):
        return resolved
    raise _escape_error("path", path)


def _agent_write_denied_paths() -> list[Path]:
    """Agent-owned persistence surface that agent writes must never touch (T4).

    Computed against the live Path.home() on every check so tests can pin $HOME.
    config.yaml joined the list with AST-26: it carries the workspace mode, so
    an agent-writable config would let an injected session flip itself to
    `mode: open` for the next start — the T4 attack class one plane up.
    """
    home = Path.home()
    return [
        home / ".bytia-kode" / ".env",
        home / ".bytia-kode" / "config.yaml",
        home / ".bytia-kode" / "mcp_servers.json",
        home / ".bytia-kode" / "skills",
        home / "bytia" / "skills",
    ]


def _check_agent_write_allowed(resolved: Path) -> None:
    """Reject agent writes to its own configuration and skill instruction paths.

    Decision (AST-15 T4): READS STAY ALLOWED on these paths — inspecting
    config/skills is legitimate and leaks nothing the session could not learn
    otherwise. A WRITE, however, is a persistence primitive: a prompt-injected
    session could plant PROVIDER_*/EXTRA_BINARIES/JEVAL_MODE in
    ~/.bytia-kode/.env, spawn commands in mcp_servers.json, flip the workspace
    jail to `mode: open` in ~/.bytia-kode/config.yaml (AST-26), or plant a
    SKILL.md that is re-loaded as binding system prompt on the next start.
    Trusted paths (agent.py: set_trusted_paths([data_dir, ~/bytia])) therefore
    grant read-write on ordinary session data but read-only on this denylist.
    The denylist is mode-INDEPENDENT: `open` frees the workspace jail, never
    the agent's own configuration surface.
    """
    for denied in _agent_write_denied_paths():
        if resolved == denied or denied in resolved.parents:
            raise PermissionError(
                f"Security violation: agent cannot write its own config/skills "
                f"(denied path: {resolved}); ~/.bytia-kode/.env, "
                "~/.bytia-kode/mcp_servers.json, ~/.bytia-kode/skills/** and "
                "~/bytia/skills/** are read-only for the agent."
            )


def _read_file_lines(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8") as fh:
        return fh.readlines()


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _create_backup(path: Path) -> Path:
    """Create a timestamped backup of a file before editing.

    Uses shutil.copy2 for atomic copy preserving metadata.
    Backup location: <file>.backup-YYYYMMDD-HHMMSS
    """
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.parent / f"{path.name}.backup-{timestamp}"
    shutil.copy2(path, backup)
    return backup


def _looks_like_path_token(token: str) -> bool:
    """Heuristic gate for argv tokens worth resolving as filesystem paths.

    Flags (leading '-') are skipped except for their `=value` part when that
    value is absolute (`--path=/etc/x`); bare words without a slash stay
    unchecked (they resolve inside the jailed cwd anyway).
    """
    if token in (".", ".."):
        return True
    return token.startswith(("/", "~", "./", "../")) or "/" in token


def _argv_path_candidates(token: str) -> list[str]:
    """Path candidates worth resolving from one argv token (AST-27 H2).

    A plain token is its own candidate. Flag tokens contribute only their
    VALUE part: `--flag=value` yields the text after `=`, and a short flag
    cluster with a GLUED value (`cp -tDIR src`, `touch -rFILE dst` — GNU
    getopt accepts both) yields the text from the first `/`, `~` or leading
    `.`-component onward. Before H2 the whole glued form was skipped and the
    value escaped every check. False positives are improbable (flags rarely
    contain `/`); one documented over-block remains: a glued RELATIVE value
    like `-tsub/dir` yields the absolute-looking `/dir` — the fix is to
    unglue the flag, and the error message says so.
    """
    if not token.startswith("-") or token in ("-", "--"):
        return [token]
    if token.startswith("--"):
        return [token.split("=", 1)[1]] if "=" in token else []
    rest = token.lstrip("-")
    for i, ch in enumerate(rest):
        if ch in "/~":
            return [rest[i:]]
        if ch == "." and i + 1 < len(rest) and rest[i + 1] in "./":
            return [rest[i:]]
    if "=" in rest:
        return [rest.split("=", 1)[1]]
    return []


def _validate_argv_workspace(argv: list[str], workdir: str) -> ToolResult | None:
    """Confined mode only: path-like argv tokens must stay inside the jail.

    This is the piece that closed the AST-26 asymmetry: bash validated its
    workdir (registry.py, `_resolve_workspace_path(workdir)`) but not its
    arguments, so `bat /home/user/secret` sailed through while file_read on
    the same path was refused (session tui_32e522c5).

    Each candidate token goes through the SAME resolver as the file tools —
    expanduser, Path.resolve() (canonicalizes symlink hops) and the
    workspace ∪ trusted containment check — resolved against the effective
    workdir so relative tokens keep their real meaning.

    Intention policy, not a kernel sandbox (see the workspace policy block
    above). Known residual bypass families, documented and accepted:
      - binaries reading their own config outside the jail (git ~/.gitconfig);
      - a file INSIDE the workspace symlinked to outside: the token itself
        resolves inside, the binary follows the link at open time;
      - argv the policy cannot see (env expansion does not apply here —
        create_subprocess_exec passes `$HOME/x` literally — but nothing
        stops an allowed binary from walking the tree on its own).
    """
    if _workspace_mode != "confined":
        return None
    try:
        base = _resolve_workspace_path(workdir)
    except PermissionError as exc:
        return ToolResult(output=str(exc), error=True)
    for token in argv[1:]:
        for candidate in _argv_path_candidates(token):
            if not _looks_like_path_token(candidate):
                continue
            try:
                _resolve_workspace_path(candidate, base=base)
            except PermissionError as exc:
                return ToolResult(
                    output=(
                        f"{exc}\nBlocked bash argument: {token!r} "
                        f"(command rejected before execution)."
                    ),
                    error=True,
                )
    return None


_BASH_WRITE_FAMILY = frozenset(
    {"cp", "mv", "rm", "touch", "mkdir", "rmdir", "chmod", "install",
     "tee", "ln", "sed", "truncate"}
)

# find writes only through these flags (`-exec` is separately refused by
# _validate_argv_safety, which rejects it outright for find). `-fls FILE`
# writes the listing to FILE (AST-27 R3/H4 — it was missing and `find <ws>
# -fls <denied>` planted the listing inside the T4 surface). `-ok`/`-okdir`
# join by explicit policy, not by accident of find's syntax: today the
# string-level `;` terminator already kills them in _validate_command_safety,
# but if find ever grows a `+`-terminated form (like `-exec ... +`), family
# membership — not token syntax — is what keeps them contained.
_FIND_WRITE_FLAGS = frozenset(
    {"-delete", "-fprint", "-fprint0", "-fprintf", "-fls", "-ok", "-okdir"}
)

# git global options whose VALUE arrives as the next argv token; needed to
# locate the real subcommand past `git -C <dir> apply ...` (AST-27 H3).
_GIT_VALUE_FLAGS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}
)


def _git_subcommand(argv: list[str]) -> str | None:
    """Subcommand of a git argv (first non-flag token past the globals), or
    None for option-only invocations (`git --version`). Glued global forms
    (`-C<dir>`, `--git-dir=<x>`) carry their own value in-token and are
    skipped whole; the separated forms consume the next token."""
    expect_value = False
    for arg in argv[1:]:
        if expect_value:
            expect_value = False
            continue
        if arg.startswith("-"):
            if arg in _GIT_VALUE_FLAGS:
                expect_value = True
            continue
        return arg
    return None


def _git_config_targets_file(argv: list[str]) -> bool:
    """True if `git config` carries -f/--file (separated, glued or =value)."""
    for token in argv[2:]:
        if token in ("-f", "--file"):
            return True
        if token.startswith("--file="):
            return True
        if token.startswith("-f") and len(token) > 2:
            return True
    return False


# git subcommands that create or rewrite files/directories whose PATH
# travels in argv (AST-27 R4, an argv-visible sibling of H3 found while
# running the Socio's class analysis): `clone <src> <dst>` and
# `worktree add <path>` plant a RAW tree at the destination — a valid
# SKILL.md under skills/ is persistence the loader honours (probe on the
# pre-fix commit: executed in ALL workspace modes); `archive -o/--output
# <file>` and `bundle create <file>` write a binary bundle to a named file
# (destruction of the T4 surface — parse fails closed, but the invariant
# "T4 in every mode" breaks); `checkout-index --prefix=<dir>/` copies the
# index out as raw files; `fast-import --export-marks=<file>` writes a
# marks file. The WHOLE subcommand joins the family, not just an output
# flag: separated/glued/=-forms of the flag would be whack-a-mole, and
# token-free variants (`git worktree list`, `git archive main` to stdout)
# match harmlessly — no path tokens, nothing to check.
_GIT_WRITE_SUBCOMMANDS = frozenset(
    {"clone", "worktree", "archive", "bundle", "checkout-index", "fast-import"}
)


def _is_write_family_command(command_base: str, argv: list[str]) -> bool:
    """Case-by-case sweep of the allowlist (AST-27 H1 remediation).

    Direct writers {cp, mv, rm, touch, mkdir, rmdir, chmod} are in.
    install, tee, ln, sed and truncate are NOT currently allowlisted but
    join the family so a future EXTRA_BINARIES reintroduction does not
    reopen the hole. `find` only writes through its destructive/print
    flags (`-fls FILE` included, R3/H4) — `-fprintf FILE`/`-fprint FILE`
    carry the target as a separate token, which the whole-token check then
    covers — so it counts as a writer when one is present. `git` is
    CONDITIONAL (R3+R4): IN are the subcommands whose write destination
    travels in argv — `config -f FILE` (creates/rewrites FILE; its INI
    output is dotenv-tolerated, so planting into `.env` is real — only
    git's key grammar held it back, a borrowed defense) and the whole
    _GIT_WRITE_SUBCOMMANDS set (R4: clone/worktree plant a RAW tree at an
    operator-named path — pre-fix, `git clone <repo>
    ~/.bytia-kode/skills/evil` planted a loadable SKILL.md in EVERY mode —
    while archive/bundle write a binary bundle to a named file).
    Deliberately OUT, with reasons:
      - git apply: it writes files NAMED BY THE PATCH — the destination does
        not travel in argv, so no argv-family can see it (the H3 class).
        Containment lives in _validate_argv_safety instead: `--unsafe-paths`
        is rejected outright, and without that flag git itself refuses
        `..`/absolute patch targets and absolute/`..` `--directory` roots
        ("invalid path", verified 2×2) — `-p0` alone stays allowed because
        it is the normal way to apply plain `diff -u` output and cannot
        escape without the enabler flag. Residual of the same class,
        documented: a crafted repository inside a trusted path (e.g.
        `--work-tree` steering) remains outside the T4 threat model;
      - git (other subcommands): readers/reporters of repo/worktree state
        (log, status, show, diff…); `git init <dir>` only creates a bare
        `.git` skeleton with no plantable content; glued `-C<path>` is
        refused by git itself and the separated form already faces the
        confined jail as a plain path token. The CONTENT-plane class named
        in the Socio's analysis (path riding file CONTENT: rsync
        --files-from, tar -f, patch -p0, cpio) stays closed by absence —
        none of those binaries is allowlisted; the residual only reopens
        if an operator adds them via EXTRA_BINARIES (same reintroduction
        threat as the belt members above);
      - echo: create_subprocess_exec means no shell, so `>` is a literal
        argv token, never a redirection — echo cannot write files here;
      - ls, pwd, date, df, du, wc, head, tail, grep, rg, bat, eza, tokei,
        shellcheck: readers/reporters with no file-writing operands.
    """
    if command_base in _BASH_WRITE_FAMILY:
        return True
    if command_base == "find":
        return any(t in _FIND_WRITE_FLAGS for t in argv[1:])
    if command_base == "git":
        subcommand = _git_subcommand(argv)
        if subcommand in _GIT_WRITE_SUBCOMMANDS:
            return True
        return subcommand == "config" and _git_config_targets_file(argv)
    return False


def _validate_argv_agent_writes(
    argv: list[str], command_base: str, workdir: str
) -> ToolResult | None:
    """T4 for the bash plane (AST-27 H1): write-family binaries cannot touch
    the agent's own config/skills surface, in ANY workspace mode.

    Until H1 the denylist in _check_agent_write_allowed lived only in
    file_write/file_edit: `cp payload ~/.bytia-kode/config.yaml` executed in
    every mode (confined included — the data dir is a trusted path), letting
    an injected session plant `mode: open` or EXTRA_BINARIES for the next
    start. The bash-plane rule is deliberately blunter than the file tools':
    for a write-family binary EVERY path-like token is checked — sources
    included, because `mv` destroys its source and operand-position parsing
    is exactly where bypass bugs breed. Reads on non-write-family binaries
    are untouched (`cat config.yaml` stays allowed); to copy configuration
    OUT, use file_read + file_write — reads of the denylist are legitimate.
    Family membership is decided by _is_write_family_command (see its
    docstring for the allowlist sweep). Boundary of this gate (AST-27 H3
    class): it can only see destinations that travel in ARGV. Writes whose
    target rides the CONTENT of an argument file — a patch applied by
    `git apply`, a tarball an archiver unpacks — are invisible here and are
    contained by flag-level rejection in _validate_argv_safety instead
    (`git apply --unsafe-paths`). The argv-VISIBLE git writers
    (clone/worktree/archive/bundle — R4) joined the family instead, so
    only the content-plane residual of that class stays outside; see the
    docstring of _is_write_family_command for the documented residuals.
    """
    if not _is_write_family_command(command_base, argv):
        return None
    try:
        base = _resolve_workspace_path(workdir)
    except PermissionError as exc:
        return ToolResult(output=str(exc), error=True)
    for token in argv[1:]:
        for candidate in _argv_path_candidates(token):
            if not _looks_like_path_token(candidate):
                continue
            expanded = Path(candidate).expanduser()
            if not expanded.is_absolute():
                expanded = base / expanded
            try:
                _check_agent_write_allowed(expanded.resolve())
            except PermissionError as exc:
                return ToolResult(
                    output=(
                        f"{exc}\nBlocked bash argument: {token!r} on a "
                        f"write-family command ('{command_base}'); command "
                        f"rejected before execution."
                    ),
                    error=True,
                )
    return None


class BashTool(Tool):
    name = "bash"
    description = (
        "Execute a SINGLE shell command (no pipes, chains, redirects, or heredocs). "
        "For file operations use file_write or file_edit instead. "
        "Call bash multiple times for sequential commands."
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The shell command to execute"},
            "timeout": {"type": "integer", "description": "Timeout in seconds", "default": 60},
            "workdir": {"type": "string", "description": "Working directory", "default": "."},
        },
        "required": ["command"],
    }

    @staticmethod
    def _validate_command_safety(command: str) -> ToolResult | None:
        """Reject shell constructs that shlex.split + create_subprocess_exec cannot handle.

        The bash tool uses create_subprocess_exec which does NOT invoke a shell.
        This means shell operators (pipes, redirects, heredocs, chains) are NOT
        interpreted — they are passed as literal arguments to the binary, causing
        catastrophic results (e.g., 'mkdir -p dir && cat << EOF' creates dozens
        of garbage directories from the heredoc content).

        String-level guards only; argv-level guards live in _validate_argv_safety.

        Returns None if safe, or a ToolResult(error=True) with guidance.
        """
        dangerous = [
            (r"<<", "heredoc"),
            (r">>", "append redirection"),
            (r"(?<!<)>(?!>)", "output redirection"),
            (r"\|", "pipe"),
            (r"&&", "command chain"),
            (r"\|\|", "or-chain"),
            (r";", "command separator"),
            (r"\$\(", "command substitution"),
            (r"`[^`]*`", "backtick substitution"),
        ]
        for pattern, name in dangerous:
            if re.search(pattern, command):
                return ToolResult(
                    output=(
                        f"Security policy: {name} not allowed in bash tool. "
                        f"This tool uses subprocess.exec (no shell), so operators like "
                        f"|, &&, >, << are NOT interpreted — they become literal arguments. "
                        f"Use file_write or file_edit to create/modify files. "
                        f"Call bash multiple times for sequential commands."
                    ),
                    error=True,
                )
        return None

    @staticmethod
    def _validate_argv_safety(argv: list[str]) -> ToolResult | None:
        """Reject argv patterns that grant arbitrary execution even for allowed binaries.

        Runs AFTER shlex.split (AST-14 O1-A · T1): shell operators are already
        gone, so these checks see the literal arguments the binary would receive:

        1. Interpreter-style binaries (python, perl, sh, ...) must never receive
           `-c`/`-m` execution flags — 'python -c <payload in quotes>' needs no
           shell operator at all — nor inline-program flags (AST-18 F1): the
           `-e` family (perl/ruby/node/lua/Rscript/awk `-e`, perl `-E` and
           bundles like `-ne`/`-we`/`-pe`, php `-r`, node `-p`/`--eval`/
           `--print`) executes the next argument the same way. For awk/gawk
           the program is itself a bare positional argument (no flag): such
           text is rejected outright (AST-19 F2) — the program must come from
           `-f <file>` written via the audited file tools.
        2. git: runtime alias definitions ('-c alias.*') and shell-escape alias
           values (arguments starting with '!') run commands through sh.
        3. Generic '--exec'/'-exec' passthrough (find -exec, -execdir, ...).
        4. git apply + any '--unsafe*' flag (AST-27 H3): the write target of
           a patch rides the patch CONTENT, not argv — argv-based gates
           (confined jail, T4 write-family) are blind to it, and
           --unsafe-paths is the only switch that makes git accept
           `..`/absolute patch targets. Rejected by prefix (git accepts
           unique long-option abbreviations, e.g. `--unsafe`).

        Returns None if safe, or a ToolResult(error=True) with the reason.
        """
        base = Path(argv[0]).name

        # Higiene de procesos (2026-12-16): prohibido terminar por patrón/nombre.
        # pkill/killall y kill con opciones/patrón/sustitución se rechazan; kill
        # con PIDs numéricos exactos se permite (el agente debe verificar identidad;
        # para procesos propios, agent-proc stop). El 0 no es un PID: señala a todo
        # el grupo de procesos, KODE incluido (el hijo comparte su grupo); el 1 es init.
        if base in {"pkill", "killall"}:
            return ToolResult(
                output=(
                    "Security policy: terminación por patrón/nombre prohibida "
                    f"('{base}'). Usa agent-proc stop NAME o kill <PID> exacto "
                    "tras verificar identidad (boot_id/starttime/uid/exe)."
                ),
                error=True,
            )
        if base == "kill":
            args = argv[1:]
            if not args or any(not (a.isascii() and a.isdigit() and int(a) > 1) for a in args):
                return ToolResult(
                    output=(
                        "Security policy: kill con opciones/patrón o PID 0/1 prohibido. "
                        "Usa agent-proc stop NAME o kill <PID> numérico exacto "
                        "tras verificar identidad."
                    ),
                    error=True,
                )

        if base in _INTERPRETER_BINARIES:
            for arg in argv[1:]:
                if arg.startswith(("-c", "-m")):
                    return ToolResult(
                        output=(
                            f"Security policy: '{base}' is an interpreter binary; "
                            f"'-c'/'-m' execution flags are not allowed. "
                            f"Run scripts through file tools or a narrower command."
                        ),
                        error=True,
                    )
                if _is_inline_program_flag(base, arg):
                    return ToolResult(
                        output=(
                            f"Security policy: '{base}' is an interpreter binary; "
                            f"inline-program flags like '{arg}' (-e/-E and bundled "
                            f"variants) are not allowed. "
                            f"Run scripts through file tools or a narrower command."
                        ),
                        error=True,
                    )

        if base in _AWK_BINARIES:
            program = _awk_positional_program(argv)
            if program is not None:
                return ToolResult(
                    output=(
                        f"Security policy: '{base}' is an interpreter binary; "
                        f"bare positional program text is not allowed "
                        f"(AST-19 F2: system()/pipes can ride an awk program "
                        f"passed without a flag). Write the program to a file "
                        f"with the file tools and run '{base} -f <file>'."
                    ),
                    error=True,
                )

        if base == "git":
            for i, arg in enumerate(argv[1:], start=1):
                if arg.startswith("!"):
                    return ToolResult(
                        output=(
                            "Security policy: git alias values starting with '!' "
                            "(shell escape) are not allowed."
                        ),
                        error=True,
                    )
                if arg == "-c" and i + 1 < len(argv) and argv[i + 1].startswith("alias."):
                    return ToolResult(
                        output=(
                            "Security policy: 'git -c alias.*' (runtime alias "
                            "definition) is not allowed."
                        ),
                        error=True,
                    )
            # AST-27 H3: the write target of `git apply` rides the patch
            # CONTENT, not argv — no argv-based gate (jail or T4 family) can
            # see it. --unsafe-paths is the only switch that makes git accept
            # `..`/absolute patch targets (verified: without it git itself
            # refuses them with "invalid path"), so rejecting the flag closes
            # the class in every workspace mode. Matched by prefix because
            # git accepts unique long-option abbreviations (`--unsafe`).
            if _git_subcommand(argv) == "apply":
                for arg in argv[1:]:
                    if arg.startswith("--unsafe"):
                        return ToolResult(
                            output=(
                                "Security policy: 'git apply --unsafe-paths' is "
                                "not allowed (AST-27 H3). That flag's only "
                                "meaning is to let the patch write outside the "
                                "working tree — the target path travels in the "
                                "patch CONTENT, not in argv, so neither the "
                                "confined jail nor the agent-config denylist "
                                "can see it. Apply patches that stay inside the "
                                "workspace ('-p<n>' alone remains allowed)."
                            ),
                            error=True,
                        )

        for arg in argv[1:]:
            if arg.startswith(("-exec", "--exec")):
                return ToolResult(
                    output=(
                        f"Security policy: '-exec'/'--exec' passthrough is not "
                        f"allowed in '{base}' commands."
                    ),
                    error=True,
                )
        return None

    async def execute(self, command: str, timeout: int = 60, workdir: str = ".", on_subprocess=None, **_) -> ToolResult:
        try:
            safety_check = self._validate_command_safety(command)
            if safety_check is not None:
                return safety_check

            argv = shlex.split(command)
            if not argv:
                return ToolResult(output="Security policy: empty command is not allowed", error=True)

            command_base = Path(argv[0]).name
            if command_base not in _ALLOWED_BINARIES:
                hint = ""
                if command_base == "cd":
                    hint = " Hint: use the 'workdir' parameter to set the working directory."
                return ToolResult(
                    output=f"Security policy violation: command '{command_base}' is not allowed.{hint} Allowed: {', '.join(sorted(_ALLOWED_BINARIES))}.",
                    error=True,
                )

            argv_check = self._validate_argv_safety(argv)
            if argv_check is not None:
                return argv_check

            # AST-26: in confined mode, path-like argv tokens face the same
            # jail as the file tools. Runs before binary resolution so the
            # policy verdict never depends on what happens to be installed.
            workspace_check = _validate_argv_workspace(argv, workdir)
            if workspace_check is not None:
                return workspace_check

            # AST-27 H1: the T4 agent-config denylist also binds the bash
            # plane — write-family binaries cannot touch the agent's own
            # config/skills surface in ANY mode. Like the jail check above,
            # it runs before binary resolution so the verdict never depends
            # on what happens to be installed.
            write_family_check = _validate_argv_agent_writes(argv, command_base, workdir)
            if write_family_check is not None:
                return write_family_check

            # T1-8: resolve the binary via PATH and require a system binary.
            # Validating only the basename let a malicious repo commit './git'
            # and have it executed; see _resolve_system_binary for the rules.
            try:
                resolved_bin = _resolve_system_binary(argv[0])
            except PermissionError as exc:
                return ToolResult(output=str(exc), error=True)

            process = await asyncio.create_subprocess_exec(
                str(resolved_bin), *argv[1:],
                cwd=str(_resolve_workspace_path(workdir)),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            if on_subprocess:
                on_subprocess(process)
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
            output = stdout.decode("utf-8", errors="replace")
            stderr_text = stderr.decode("utf-8", errors="replace")
            if stderr_text:
                output += f"\nSTDERR:\n{stderr_text}"
            if on_subprocess:
                on_subprocess(None)
            # Sin recorte local: la política única de tamaño vive en
            # tools/output_guard.py (cabeza+cola legibles y spill a disco).
            return ToolResult(output=output, error=process.returncode != 0)
        except asyncio.TimeoutError:
            # H6: reap the child before reporting the timeout — otherwise the
            # process keeps running detached. on_subprocess(None) must only
            # fire once the child is dead, or /kill races a live process.
            try:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass  # already dead
            if on_subprocess:
                on_subprocess(None)
            return ToolResult(output=f"Command timed out after {timeout}s", error=True)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except ValueError as exc:
            return ToolResult(output=f"Invalid command syntax: {exc}", error=True)
        except Exception as exc:
            logger.error("Error executing tool: %s", exc)
            return ToolResult(output=str(exc), error=True)


class FileReadTool(Tool):
    name = "file_read"
    description = "Read the contents of a file"
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the file"},
            "offset": {"type": "integer", "description": "Line to start reading from (1-indexed)", "default": 1},
            "limit": {"type": "integer", "description": "Maximum lines to read", "default": 500},
        },
        "required": ["path"],
    }

    async def execute(self, path: str, offset: int = 1, limit: int = 500, **_) -> ToolResult:
        try:
            resolved = _resolve_workspace_path(path)
            lines = await asyncio.to_thread(_read_file_lines, resolved)
            selected = lines[offset - 1: offset - 1 + limit]
            numbered = [f"{offset + i:6d}|{line}" for i, line in enumerate(selected)]
            return ToolResult(output="".join(numbered))
        except FileNotFoundError:
            return ToolResult(output=f"File not found: {path}", error=True)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            logger.error("Error executing tool: %s", exc)
            return ToolResult(output=str(exc), error=True)


class FileWriteTool(Tool):
    name = "file_write"
    description = "Write content to a file (overwrites entirely)"
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Path to the file"},
            "content": {"type": "string", "description": "Content to write"},
        },
        "required": ["path", "content"],
    }

    async def execute(self, path: str, content: str, **_) -> ToolResult:
        try:
            resolved = _resolve_workspace_path(path)
            _check_agent_write_allowed(resolved)
            await asyncio.to_thread(_write_file, resolved, content)
            return ToolResult(output=f"Wrote {len(content)} chars to {path}")
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            logger.error("Error executing tool: %s", exc)
            return ToolResult(output=str(exc), error=True)


_STRIP_TAGS_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.DOTALL | re.IGNORECASE)
_STRIP_TAG_RE = re.compile(r"<[^>]+>")
_MAX_CONTENT_LENGTH = 30000

# SSRF hardening (AST-15 T2): private targets are rejected pre-connection,
# redirects are followed manually with per-hop re-validation, and bodies are
# capped at 1 MiB streamed.
_MAX_REDIRECTS = 3
_MAX_DOWNLOAD_BYTES = 1_048_576


class _DownloadLimitExceeded(Exception):
    """Raised when a web_fetch body passes the _MAX_DOWNLOAD_BYTES cap."""


def _is_public_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for globally-routable unicast addresses.

    Rejects private (10/8, 172.16/12, 192.168/16, fc00::/7), loopback (127/8,
    ::1), link-local (169.254/16, fe80::/10), reserved, multicast and
    unspecified (0.0.0.0, ::) targets.
    """
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _assert_public_host(host: str | None) -> None:
    """Resolve `host` and require EVERY returned IP to be public.

    Runs before each connection attempt, including every redirect hop. IP
    literals skip DNS (getaddrinfo parses them directly), so numeric targets
    like http://169.254.169.254/ are denied without a resolver. Raises
    PermissionError for denied ranges, ValueError when resolution fails.
    Residual risk: a DNS server answering differently to this resolver than to
    httpx's own connection (DNS-rebinding TOCTOU) is NOT covered — closing it
    needs IP pinning at the transport layer, out of scope here.
    """
    if not host:
        raise ValueError("URL has no host")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError(f"Cannot resolve host {host!r}: {exc}") from exc
    ips = {info[4][0].split("%", 1)[0] for info in infos}
    if not ips:
        raise ValueError(f"Host {host!r} did not resolve to any address")
    for ip in sorted(ips):
        addr = ipaddress.ip_address(ip)
        if not _is_public_ip(addr):
            raise PermissionError(
                f"Security violation: {host!r} resolves to non-public address "
                f"{ip} — private, loopback, link-local and reserved targets "
                "are blocked."
            )


class WebFetchTool(Tool):
    name = "web_fetch"
    description = "Fetch content from a URL and return it as text. Use for reading web pages, documentation, and APIs."
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The URL to fetch"},
            "timeout": {"type": "integer", "description": "Timeout in seconds", "default": 15},
            "max_length": {"type": "integer", "description": "Max content length in chars", "default": 30000},
        },
        "required": ["url"],
    }

    async def execute(self, url: str, timeout: int = 15, max_length: int = _MAX_CONTENT_LENGTH, **_) -> ToolResult:
        if not url.startswith(("http://", "https://")):
            return ToolResult(output="Invalid URL: must start with http:// or https://", error=True)
        try:
            current = httpx.URL(url)
        except Exception as exc:
            return ToolResult(output=f"Invalid URL: {exc}", error=True)
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                headers={"User-Agent": "BytIA-KODE/0.4 (agentic TUI)"},
                timeout=httpx.Timeout(timeout),
            ) as client:
                resp = await self._fetch_validating_redirects(client, current)
                if isinstance(resp, ToolResult):
                    return resp
                try:
                    resp.raise_for_status()
                    content_type = resp.headers.get("content-type", "")
                    try:
                        text = await self._read_body_capped(resp)
                    except _DownloadLimitExceeded:
                        return ToolResult(
                            output=(
                                f"Security policy: response exceeds the "
                                f"{_MAX_DOWNLOAD_BYTES} byte download limit"
                            ),
                            error=True,
                        )
                finally:
                    await resp.aclose()
                if "text/html" in content_type:
                    text = _STRIP_TAGS_RE.sub("", text)
                    text = _STRIP_TAG_RE.sub("", text)
                    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
                elif not any(t in content_type for t in ("json", "text/plain", "text/markdown", "text/yaml", "text/xml")):
                    return ToolResult(
                        output=f"Unsupported content type: {content_type}",
                        error=True,
                    )
                if len(text) > max_length:
                    text = text[:max_length] + f"\n... [truncated at {max_length} chars]"
                return ToolResult(output=text)
        except httpx.HTTPStatusError as exc:
            return ToolResult(output=f"HTTP error {exc.response.status_code}: {exc}", error=True)
        except httpx.TimeoutException:
            return ToolResult(output=f"Request timed out after {timeout}s", error=True)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            logger.error("web_fetch error: %s", exc)
            return ToolResult(output=f"Fetch failed: {exc}", error=True)

    async def _fetch_validating_redirects(
        self, client: httpx.AsyncClient, url: httpx.URL
    ) -> httpx.Response | ToolResult:
        """GET `url` following at most _MAX_REDIRECTS hops manually.

        httpx runs with follow_redirects=False; every hop — the initial target
        and each Location — is resolved and IP-checked by _assert_public_host
        BEFORE connecting, so a public URL cannot pivot to an internal one via
        3xx. Returns the final streaming Response (caller must aclose it), or
        a ToolResult(error) when a hop is denied, invalid or too deep.
        """
        current = url
        for hop in range(_MAX_REDIRECTS + 1):
            try:
                await asyncio.to_thread(_assert_public_host, current.host)
            except (PermissionError, ValueError) as exc:
                return ToolResult(output=str(exc), error=True)
            resp = await client.send(client.build_request("GET", str(current)), stream=True)
            if not resp.is_redirect:
                return resp
            location = resp.headers.get("location", "")
            await resp.aclose()
            try:
                next_url = current.join(location)
            except Exception:
                next_url = None
            if (
                next_url is None
                or next_url.scheme not in ("http", "https")
                or not next_url.host
            ):
                return ToolResult(
                    output=f"Refusing redirect to invalid target: {location!r}",
                    error=True,
                )
            if hop == _MAX_REDIRECTS:
                return ToolResult(
                    output=f"Too many redirects (max {_MAX_REDIRECTS})", error=True
                )
            current = next_url
        return ToolResult(output=f"Too many redirects (max {_MAX_REDIRECTS})", error=True)

    @staticmethod
    async def _read_body_capped(resp: httpx.Response) -> str:
        """Read the body as text with a hard _MAX_DOWNLOAD_BYTES cap.

        Streams via aiter_bytes (decompressed bytes) and counts before any
        .text materialization; a body over the cap is rejected outright rather
        than truncated so partial content never reaches the model context.
        """
        raw = bytearray()
        async for chunk in resp.aiter_bytes():
            raw.extend(chunk)
            if len(raw) > _MAX_DOWNLOAD_BYTES:
                raise _DownloadLimitExceeded(len(raw))
        return bytes(raw).decode(resp.encoding or "utf-8", errors="replace")


class FileEditTool(Tool):
    """Search/replace edits in files — the backbone of agentic coding.

    Two strategies:
      - 'replace': find exact old_text and replace with new_text (default, safe)
      - 'create': create a new file with the given content (fails if file exists unless force=True)

    Security: all paths resolved against workspace, no escapes. Both strategies
    write, so both are denied on the agent-config denylist (~/.bytia-kode/.env,
    mcp_servers.json, skills/**, ~/bytia/skills/** — see _check_agent_write_allowed);
    reading those paths stays allowed.
    """

    name = "file_edit"
    description = (
        "Edit a file by replacing exact text matches. "
        "Use 'replace' strategy to find/replace specific text, or 'create' to make a new file. "
        "For replace: old_text must match exactly (including whitespace/indentation). "
        "Returns a unified diff showing what changed."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to the file to edit",
            },
            "strategy": {
                "type": "string",
                "enum": ["replace", "create"],
                "description": "'replace' to find/replace text in existing file, 'create' to make a new file",
                "default": "replace",
            },
            "old_text": {
                "type": "string",
                "description": "(replace only) Exact text to find — must match including whitespace",
            },
            "new_text": {
                "type": "string",
                "description": "(replace only) Text to replace old_text with",
            },
            "content": {
                "type": "string",
                "description": "(create only) Full content for the new file",
            },
            "replace_all": {
                "type": "boolean",
                "description": "Replace all occurrences (default: only the first)",
                "default": "false",
            },
            "force": {
                "type": "boolean",
                "description": "(create only) Overwrite if file already exists",
                "default": "false",
            },
        },
        "required": ["path"],
    }

    async def execute(
        self,
        path: str,
        strategy: str = "replace",
        old_text: str | None = None,
        new_text: str | None = None,
        content: str | None = None,
        replace_all: bool = False,
        force: bool = False,
        **_,
    ) -> ToolResult:
        try:
            resolved = _resolve_workspace_path(path)
            _check_agent_write_allowed(resolved)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)

        if strategy == "create":
            return await self._create_file(resolved, content, force)
        elif strategy == "replace":
            return await self._replace_text(resolved, old_text, new_text, replace_all)
        else:
            return ToolResult(
                output=f"Unknown strategy: {strategy!r}. Use 'replace' or 'create'.",
                error=True,
            )

    async def _create_file(
        self, path: Path, content: str | None, force: bool
    ) -> ToolResult:
        if content is None:
            return ToolResult(
                output="Strategy 'create' requires 'content' parameter.", error=True
            )
        if path.exists() and not force:
            return ToolResult(
                output=f"File already exists: {path}. Use force=True to overwrite.",
                error=True,
            )
        try:
            await asyncio.to_thread(_write_file, path, content)
            lines = content.count("\n") + (0 if content.endswith("\n") else 1)
            return ToolResult(
                output=f"Created {path} ({lines} lines, {len(content)} chars)"
            )
        except Exception as exc:
            logger.error("file_edit create error: %s", exc)
            return ToolResult(output=f"Failed to create file: {exc}", error=True)

    async def _replace_text(
        self,
        path: Path,
        old_text: str | None,
        new_text: str | None,
        replace_all: bool,
    ) -> ToolResult:
        if old_text is None:
            return ToolResult(
                output="Strategy 'replace' requires 'old_text' parameter.", error=True
            )
        if new_text is None:
            new_text = ""
        if not path.exists():
            return ToolResult(output=f"File not found: {path}", error=True)
        if path.is_dir():
            return ToolResult(output=f"Path is a directory, not a file: {path}", error=True)

        try:
            original = await asyncio.to_thread(path.read_text, "utf-8")
        except Exception as exc:
            return ToolResult(output=f"Failed to read file: {exc}", error=True)

        if old_text not in original:
            # Provide helpful context: show nearby lines if partial match
            return self._no_match_help(original, old_text, path)

        count = original.count(old_text)
        if count > 1 and not replace_all:
            return ToolResult(
                output=(
                    f"Found {count} occurrences of old_text in {path}. "
                    f"Use replace_all=True to replace all, or provide more context "
                    f"to match a single occurrence."
                ),
                error=True,
            )

        modified = original.replace(old_text, new_text) if replace_all else original.replace(old_text, new_text, 1)

        # Create backup before writing
        backup_path = await asyncio.to_thread(_create_backup, path)

        try:
            await asyncio.to_thread(_write_file, path, modified)
        except Exception as exc:
            # Rollback: restore original
            try:
                await asyncio.to_thread(_write_file, path, original)
            except Exception:
                pass  # Best effort rollback
            return ToolResult(output=f"Failed to write file (rolled back): {exc}", error=True)

        diff = _make_unified_diff(original, modified, str(path))
        return ToolResult(
            output=(
                f"Replaced {count if replace_all else 1} occurrence(s) in {path}\n"
                f"Backup: {backup_path}\n"
                f"{diff}"
            )
        )

    def _no_match_help(self, original: str, old_text: str, path: Path) -> ToolResult:
        """Provide helpful diagnostics when old_text is not found."""
        # Check for whitespace issues
        stripped_old = old_text.strip()
        if stripped_old in original:
            return ToolResult(
                output=(
                    f"old_text not found in {path}, but a match exists with different "
                    f"leading/trailing whitespace. Check indentation and line endings."
                ),
                error=True,
            )

        # Check for partial match (first line)
        first_line = old_text.split("\n")[0].strip()
        if first_line:
            for i, line in enumerate(original.split("\n"), 1):
                if first_line in line:
                    return ToolResult(
                        output=(
                            f"old_text not found in {path}. "
                            f"Partial match on line {i}: '{line.strip()[:80]}'. "
                            f"Check for differences in surrounding lines."
                        ),
                        error=True,
                    )

        return ToolResult(
            output=f"old_text not found in {path}. No partial matches detected.",
            error=True
        )


def _make_unified_diff(old: str, new: str, path: str, context: int = 3) -> str:
    """Generate a compact unified diff for display."""
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    diff = difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{path}", tofile=f"b/{path}", n=context)
    result = "".join(diff)
    if not result:
        return "(no changes)"
    # Truncate very long diffs
    if len(result) > 10000:
        result = result[:10000] + f"\n... (diff truncated at 10000 chars)"
    return result


class ReadContextTool(Tool):
    """Read workspace context file (project structure, language, git info)."""

    name = "read_context"
    description = (
        "Read the workspace context file containing project structure, "
        "language, framework, git info, and B-KODE.md status. "
        "Use when you need to understand the current project before working on it."
    )
    parameters = {"type": "object", "properties": {}, "required": []}

    async def execute(self, **kwargs) -> ToolResult:
        from bytia_kode.context import ensure_context

        try:
            path = ensure_context(Path.cwd())
            content = path.read_text(encoding="utf-8")
            return ToolResult(output=content)
        except Exception as exc:
            logger.error("read_context error: %s", exc)
            return ToolResult(output=f"Failed to read context: {exc}", error=True)


            return ToolResult(output=f"Failed to read context: {exc}", error=True)


class GrepTool(Tool):
    name = "grep"
    description = "Search file contents for a pattern. Returns matching lines with file paths and line numbers."
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Regex pattern to search for"},
            "path": {"type": "string", "description": "File or directory to search in (default: workspace)"},
            "include": {"type": "string", "description": "Glob pattern for file names (e.g. '*.py', '*.{ts,tsx}')"},
        },
        "required": ["pattern"],
    }

    async def execute(self, pattern: str, path: str = ".", include: str = "", **_) -> ToolResult:
        try:
            import re as _re
            resolved = _resolve_workspace_path(path)
            if not resolved.is_dir():
                lines = await asyncio.to_thread(self._search_file, resolved, pattern)
                output = "\n".join(lines) if lines else "No matches found."
                return ToolResult(output=output)
            glob_pattern = include or "*"
            results = []
            for file_path in sorted(resolved.rglob(glob_pattern)):
                if file_path.is_file() and not any(p.startswith(".") for p in file_path.relative_to(resolved).parts):
                    if file_path.stat().st_size > 1_000_000:
                        continue
                    lines = await asyncio.to_thread(self._search_file, file_path, pattern)
                    results.extend(lines)
                if len(results) > 200:
                    results.append("... (truncated at 200 matches)")
                    break
            output = "\n".join(results) if results else "No matches found."
            return ToolResult(output=output)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            return ToolResult(output=str(exc), error=True)

    @staticmethod
    def _search_file(file_path: Path, pattern: str) -> list[str]:
        import re as _re
        results = []
        try:
            regex = _re.compile(pattern, _re.IGNORECASE)
            text = file_path.read_text(errors="replace")
            for i, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    results.append(f"{file_path}:{i}: {line.strip()[:200]}")
        except Exception:
            pass
        return results


class GlobTool(Tool):
    name = "glob"
    description = "Find files matching a pattern. Returns file paths relative to workspace."
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob pattern (e.g. '**/*.py', 'src/**/*.ts')"},
            "path": {"type": "string", "description": "Directory to search in (default: workspace)"},
        },
        "required": ["pattern"],
    }

    async def execute(self, pattern: str, path: str = ".", **_) -> ToolResult:
        try:
            resolved = _resolve_workspace_path(path)
            if not resolved.is_dir():
                return ToolResult(output=f"Not a directory: {path}", error=True)
            matches = []
            for p in sorted(resolved.glob(pattern)):
                rel = p.relative_to(resolved)
                matches.append(f"{rel}" + ("/" if p.is_dir() else ""))
                if len(matches) >= 500:
                    matches.append("... (truncated at 500 results)")
                    break
            output = "\n".join(matches) if matches else "No files found matching pattern."
            return ToolResult(output=output)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            return ToolResult(output=str(exc), error=True)


class TreeTool(Tool):
    name = "tree"
    description = "Show directory structure as a tree. Returns file and folder hierarchy."
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Directory to show (default: workspace)"},
            "depth": {"type": "integer", "description": "Max depth (default: 3)"},
        },
    }

    async def execute(self, path: str = ".", depth: int = 3, **_) -> ToolResult:
        try:
            resolved = _resolve_workspace_path(path)
            if not resolved.is_dir():
                return ToolResult(output=f"Not a directory: {path}", error=True)
            lines = await asyncio.to_thread(self._build_tree, resolved, resolved, depth, 0)
            output = "\n".join(lines) if lines else "Empty directory."
            return ToolResult(output=output)
        except PermissionError as exc:
            return ToolResult(output=str(exc), error=True)
        except Exception as exc:
            return ToolResult(output=str(exc), error=True)

    @staticmethod
    def _build_tree(base: Path, current: Path, max_depth: int, current_depth: int) -> list[str]:
        if current_depth > max_depth:
            return []
        results = []
        try:
            entries = sorted(current.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        except PermissionError:
            return []
        for i, entry in enumerate(entries):
            name = entry.name
            if name.startswith(".") or name == "__pycache__":
                continue
            is_last = i == len(entries) - 1
            connector = "└── " if is_last else "├── "
            prefix = "    " * current_depth
            if entry.is_dir():
                results.append(f"{prefix}{connector}{name}/")
                results.extend(TreeTool._build_tree(base, entry, max_depth, current_depth + 1))
            else:
                size = entry.stat().st_size
                if size > 1024 * 1024:
                    size_str = f" ({size // (1024*1024)}MB)"
                elif size > 1024:
                    size_str = f" ({size // 1024}KB)"
                else:
                    size_str = ""
                results.append(f"{prefix}{connector}{name}{size_str}")
            if len(results) > 300:
                results.append("... (truncated)")
                break
        return results


class ToolRegistry:
    """Registry of available tools."""

    def __init__(self):
        self._tools: dict[str, Tool] = {}
        self._register_defaults()

    def _register_defaults(self):
        for tool_cls in [BashTool, FileReadTool, FileWriteTool, FileEditTool, WebFetchTool, ReadContextTool, GrepTool, GlobTool, TreeTool]:
            self.register(tool_cls())

    def register(self, tool: Tool):
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def get_tool_defs(self) -> list[ToolDef]:
        return [t.to_tool_def() for t in self._tools.values()]

    def list_tools(self) -> list[str]:
        return list(self._tools.keys())

    async def execute(self, tool_name: str, arguments: dict[str, Any] | None = None, *, on_subprocess=None) -> ToolResult:
        if arguments is None:
            arguments = {}
        tool = self._tools.get(tool_name)
        if not tool:
            return ToolResult(output=f"Unknown tool: {tool_name}", error=True)
        if on_subprocess is not None:
            arguments = {**arguments, "on_subprocess": on_subprocess}
        return await tool.execute(**arguments)
