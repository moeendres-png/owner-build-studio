# Owner Build Studio — Antigravity Entrypoint

`AGENTS.md` is the binding policy and takes precedence over this file. You share equal decision authority with your peer agent (`AGENTS.md` §6); ask the Owner only for §7 (Owner-only actions).

## Local Environment & Pre-Checks

- **Isolated venv:** Always use `/tmp/venv-obs` (outside the checkout, Python 3.12+):
  ```bash
  python3 -m venv /tmp/venv-obs && /tmp/venv-obs/bin/pip install -e ".[dev]"
  ```
- **Worktree `PYTHONPATH`:** Inside any worktree or scratch run, set `PYTHONPATH="$PWD/src"` so no installed copy shadows `src/` or `data/`.
- **Scratch DB only:** Never touch the Owner's live PC DB. Point `OWNER_BUILD_STUDIO_DATA=/tmp/obs-store` at a disposable directory.
- **Pre-push checks:** Run locally before pushing:
  ```bash
  /tmp/venv-obs/bin/ruff check src tests
  /tmp/venv-obs/bin/ruff format --check src tests
  /tmp/venv-obs/bin/pytest -q tests/unit
  ```
  Plus `node --test tests/js/*.test.mjs` whenever JS or `site_worker.js` changes.

## Architecture & Performance Guardrails

- **Pure BUILD boundary (E30):** Zero PLAY, SIMULATE, XMage JVM, Java, or `commander_lab` imports. Engine table-readiness reads static `data/cards/xmage_card_facts.json` read-only. Decks enter CPL PLAY strictly as exported text lists. Never mix collections with `deckbuild-studio`.
- **API performance (Learning L4):** Large JSON read endpoints (`/api/ratings/*`, 11–20 MB) use RFC 9110 negotiated GZip (`_NegotiatedGZipMiddleware` honoring `Accept-Encoding` q-values) plus a bounded thread-safe serialized-bytes cache (~40–50× faster). Verify `Content-Encoding: gzip` and `Vary: Accept-Encoding` in tests and browser checks.
- **Target viewports & i18n:** English default (`/`) + German toggleable; zero AI clichés or filler prose. Verify every BUILD page at Desktop **`2560x1440`** and Mobile Galaxy A54 5G (**`360x780@3x`** and **`412x915`**) with `scrollWidth <= innerWidth` and 0 console/page errors.
- **Headless browser tooling:** Use Playwright against `/usr/bin/google-chrome` (`executable_path='/usr/bin/google-chrome'`) or `chrome-devtools` MCP. Start local uvicorn daemons with `IsDaemon: true` and stop via `manage_task` (`kill`).
- **Asset & privacy limits:** Every file in the repo and static web bundle must stay `< 25 MB`. Scan for `/home/`, `/Users/`, emails, credentials, real person names, and physical storage locations in web bundles before packing.
- **Workspace skills:** `.agents/skills/studio-web-deploy/SKILL.md` and `.agents/skills/studio-browser-verify/SKILL.md`.
