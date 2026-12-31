# Owner Build Studio — Static Web Build & Cloudflare Workers Deployment

Owner Build Studio runs directly in the browser via Python/WebAssembly (`Pyodide`, `web/`) and
serves static assets behind Cloudflare Workers Static Assets (`wrangler.jsonc`, `site_worker.js`)
and Cloudflare Access.

> **Owner-only boundary (`AGENTS.md` §7):** Building and locally verifying the bundle may be done by
> agents. Publishing to Cloudflare, creating or changing Cloudflare Access applications/policies,
> and managing domains or secrets are strictly Owner-only actions.

## 1. Local Static Bundle Build

Prepare a freshly seeded SQLite store (never the Owner's live PC database):

```bash
python3 scripts/build_web.py \
  --store /tmp/obs-m4-store \
  --out ./dist-web \
  --data-date 2026-12-31 \
  --requests /tmp/obs-requests.json
```

Key guarantees enforced by `scripts/build_web.py`:

- **7 BUILD pages + `curated_view/index.html`:** Zero PLAY, SIMULATE, or `nur_pc.html` pages.
- **English default (`/`), German toggleable:** `web.json["language"]` sets
  `{"key": "studio.workspace.language", "first": "en"}`.
- **Pre-baked responses:** Stored under `web.json["answers"]` with SQLite table-group provenance.
- **Privacy & size guards (fail closed):**
  - Strips `card_location` rows and blocks any physical storage location marker in the packed store
    and pre-baked JSON answers.
  - Refuses stores with personal working drafts/marks/notes or `PRICE_TABLES` unless explicitly
    requested (`--allow-prices`).
  - Scans output assets for private emails and local username paths (`/home/...`, `/Users/...`).
  - Enforces Cloudflare's `< 25 MB` single-asset limit on every file in `./dist-web`.

## 2. Local Verification

Run the Node tests for `site_worker.js` (Access JWT RS256 fail-closed `403`, `/` -> `/shell.html`,
English `404`), OPFS slot migration, and UI contracts:

```bash
node --test tests/js/*.test.mjs
```

Preview locally with Wrangler (does not publish):

```bash
npx wrangler dev
```

## 3. Owner-Only Cloudflare Workers + Access Deployment

Always configure **Cloudflare Access BEFORE uploading assets**:

1. Create a Cloudflare Access self-hosted application protecting the target hostname (all paths
   `/*`, Owner identity policy only). Note the Team Domain (`ACCESS_TEAM_DOMAIN`) and Application
   Audience tag (`ACCESS_AUD`).
2. Confirm `wrangler.jsonc` keeps `"workers_dev": false`, `"preview_urls": false`, and
   `"run_worker_first": true`.
3. Set `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD` as Worker variables/secrets so `site_worker.js`
   independently verifies `Cf-Access-Jwt-Assertion` (RS256, fail-closed `403` with
   `Cache-Control: no-store`) as defense in depth.
4. Build `./dist-web` from a clean commit and deploy as the Owner:

```bash
npx wrangler deploy
```

## 4. Deck Exchange with Commander Playtest Lab

Decks edited in Owner Build Studio stay browser-local (OPFS) and can be backed up via the shell
Backup dialog (`.json.gz`). To playtest or simulate a deck in `commander-playtest-lab`, export it
from the builder as a plain text list (`1 Card Name` per line) and paste/import it in CPL PLAY.
