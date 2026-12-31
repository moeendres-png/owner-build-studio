# Owner Build Studio — Peer Agent Entrypoint

Read `AGENTS.md` first; it is the binding policy for `moeendres-png/owner-build-studio` and takes precedence over this file. You hold equal decision authority with your peer agent outside the Owner-only list (`AGENTS.md` §6–§7).

## Quick Start

```bash
python3 -m venv /tmp/venv-obs
/tmp/venv-obs/bin/pip install -e ".[dev]"
/tmp/venv-obs/bin/ruff check src tests
/tmp/venv-obs/bin/ruff format --check src tests
/tmp/venv-obs/bin/pytest -q tests/unit
```

## Key Invariants

- **Pure BUILD (E30):** No PLAY, SIMULATE, XMage JVM, Java, or `commander_lab` imports. Collections never mix with `deckbuild-studio`.
- **Two equal commanders:** Chulane, Teller of Tales (E31 baseline) and Tam, the Possibility (E29 equal target).
- **UI & viewports:** English default (`/`), German toggleable, zero AI clichés/filler; verify `2560x1440`, `360x780@3x`, and `412x915`.
- **Performance:** Preserve RFC 9110 negotiated GZip + bounded serialized-bytes cache on `/api/ratings/*`.
- **PR gate:** Branch from `origin/main`, `Refs #N` (never `Closes #N`), fresh-context review PASS recorded on exact head SHA before merge, read back merge commit.
- **Owner-only boundary:** Never publish/upload to Cloudflare, modify Cloudflare Access, write to the live PC DB, or commit sensitive data.
