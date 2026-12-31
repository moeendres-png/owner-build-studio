---
name: studio-browser-verify
description: >-
  Use this skill when verifying Owner Build Studio UI pages (`index.html`,
  `tisch.html`, `bewertungen.html`, `tierliste.html`, `decks.html`,
  `daten.html`) in a real headless browser across Desktop 2560x1440 and Mobile
  Galaxy A54 5G (360x780@3x, 412x915) viewports, including EN/DE i18n and
  RFC 9110 GZip API verification.
---

# Owner Build Studio — Real-Browser & API Verification

Verify every UI and API change in a real browser across all three Owner target viewports:

- **Desktop:** `2560x1440` (1440p)
- **Mobile Galaxy A54 5G (default display scaling):** `360x780` (`device_scale_factor=3`)
- **Mobile Galaxy A54 5G (standard viewport):** `412x915`

## Setup

1. **Scratch DB only — never touch the Owner's live PC DB:**
   ```bash
   rm -rf /tmp/obs-browser-test && mkdir -p /tmp/obs-browser-test
   ```
2. Launch uvicorn as a daemon (`IsDaemon: true`) with `PYTHONPATH="$PWD/src"`:
   ```bash
   PYTHONPATH="$PWD/src" OWNER_BUILD_STUDIO_DATA=/tmp/obs-browser-test \
     /tmp/venv-obs/bin/python -m uvicorn --factory owner_build_studio.web:create_app \
     --host 127.0.0.1 --port 8765
   ```
3. **API & RFC 9110 GZip check (Learning L4):**
   - Large JSON endpoints (`/api/ratings/*`, 11–20 MB) rely on RFC 9110 negotiated GZip (`_NegotiatedGZipMiddleware`) plus a bounded thread-safe serialized-bytes cache (~40–50× speedup).
   - Verify before opening pages:
     ```bash
     curl -sSI -H "Accept-Encoding: gzip" "http://127.0.0.1:8765/api/ratings/chulane?players=6"
     curl -sSI -H "Accept-Encoding: gzip;q=0" "http://127.0.0.1:8765/api/ratings/chulane?players=6"
     ```
     Confirm `200 OK`, `Content-Encoding: gzip` and `Vary: Accept-Encoding` on the first request, and NO `Content-Encoding: gzip` when `gzip;q=0`.

## Automated Browser Verification (Playwright + `/usr/bin/google-chrome`)

Run headless Chrome via Playwright against `/usr/bin/google-chrome` (plus `chrome-devtools` MCP for visual inspection when available):

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
    # Test (2560, 1440, 1), (412, 915, 2.625), (360, 780, 3)
```

Verify on every BUILD page (`index.html`, `tisch.html`, `bewertungen.html`, `tierliste.html`, `decks.html`, `daten.html`):

1. **Zero errors:** 0 `console.error`, 0 `pageerror`, 0 failed same-origin `/api/*` or static asset requests (`status >= 400`).
2. **No horizontal overflow:** `document.documentElement.scrollWidth <= window.innerWidth` at `2560x1440`, `412x915`, and `360x780@3x`.
3. **i18n contract:**
   - Default load renders English (`document.documentElement.lang === "en"`, English nav/headings, zero stray German UI strings).
   - Switching `#studio-language` to `"de"` toggles cleanly to German (`lang === "de"`) and persists across navigation.
4. **Pure BUILD nav:** Zero PLAY, SIMULATE, Bridge, or PC-only stub links in the shell navigation.
5. **Tile selector note:** Image-backed tiles render `<img alt="...">`, so `el.textContent` omits card names. Locate tiles via `el.getAttribute("aria-label")?.includes("<Card Name>")` or `#pool-body .tile`.

## Cleanup

1. Stop the daemon uvicorn task with `manage_task` (`Action: "kill"`).
2. Remove `/tmp/obs-browser-test` and temporary screenshot/log artifacts outside the repo.
