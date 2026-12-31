# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 0.9.x   | Yes       |
| < 0.9   | No        |

BytIA KODE is in Alpha (`Development Status :: 3 - Alpha`). Security updates are applied to the latest release only.

## Reporting a Vulnerability

**Do not report security vulnerabilities through public GitHub issues.**

Preferred channel: **GitHub Private Vulnerability Reporting** (Security tab → "Report a vulnerability") — private by default, no email exposure.

Alternatively, email **pedro@asturwebs.es** with subject `B-KODE Security: <brief description>`.

### What to include

- Type of issue (command injection, path traversal, token leak, etc.)
- Full steps to reproduce
- Affected version
- Any known workarounds

### Response timeline

- **Acknowledgment** within 48 hours
- **Initial assessment** within 7 days
- **Fix or mitigation** timeline communicated after assessment

### Security Model

BytIA KODE implements defense-in-depth:

- **BashTool:** allowlist of 26 binaries, `shell=False`, `shlex.split()`, shell operators blocked
- **File tools:** sandbox to CWD + trusted paths (`~/.bytia-kode/`)
- **Telegram:** fail-secure by default (denies all without `TELEGRAM_ALLOWED_USERS`)
- **Secrets gate:** `scripts/check_secrets.py` runs in CI on every push (`ci.yml` + `release.yml`); an opt-in local pre-commit hook (`.githooks/`, activation documented in `CONTRIBUTING.md`) additionally runs metadata validation, secrets scan, README claims and report-citation checks plus the test suite before each local commit

See `docs/ARCHITECTURE.md` for full security architecture details.

## Known Security Considerations

- `safe_mode` toggle is visual-only, does not harden the backend
- The optional `local` extra pulls in `diskcache` 5.6.3 through `llama-cpp-python` (PYSEC-2026-2447, no fixed release yet). It is only exploitable by someone who can already write to the cache directory; the default install does not include it
- Token estimation uses heuristic (`chars/3`), not a real tokenizer
- Extra binaries can be added via `EXTRA_BINARIES` env var — users are responsible for their selections
