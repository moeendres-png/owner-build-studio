---
name: studio-web-deploy
description: >-
  Use this skill when building, verifying, or preparing the standalone static
  web bundle of Owner Build Studio for Cloudflare Workers Static Assets and
  Access (`scripts/build_web.py`, `wrangler.jsonc`, `site_worker.js`).
---

# Owner Build Studio — Static Web Bundle

Remember `AGENTS.md` §7: publishing or uploading to Cloudflare and creating or modifying Cloudflare Access policies are strictly Owner-only actions. Prepare and locally verify the bundle and Worker; never publish live without explicit Owner instruction.

## Build Steps

1. Start from a clean commit on the target branch (or merged `main`):
   - `scripts/build_web.py` inspects `git status` and `git ls-files`, so stage and commit all tracked additions and deletions first.
2. Always pass `PYTHONPATH="$PWD/src"` when running inside a git worktree so no installed package shadows `src/` or `data/`.
3. **Re-seeding `chulane-current` in a scratch SQLite DB** (when refreshing an existing scratch store):
   - Delete deck tables in strict FK order: `deck_branch`, `deck_draft`, `deck_module`, `deck_primer`, `deck_label`, `deck_revision_card`, `deck_revision`, `deck`.
   - Open the store via `StudioStore.open(store_dir)` and re-seed via `import_all._seed_repo_deck(...)`.
   - Rewrite any `@<hash>` revision IDs inside `--requests` to match the newly seeded revision ID before running the web build.
   - Note that `/api/revisions/...` returns `card_id`s rather than card names; join against the `card` table to verify card names in the seeded revision.
4. Build with `--requests <file>` when Playwright recording is not used (verify zero stale commander names appear in `<file>`). Never pass `--zip` inside a 600 s-capped shell; pack separately with `tar -czf`:

   ```bash
   PYTHONPATH="$PWD/src" /tmp/venv-obs/bin/python scripts/build_web.py \
     --store /tmp/obs-web-store \
     --cache /tmp/obs-web-runtime \
     --out /tmp/obs-web-out \
     --data-date <YYYY-MM-DD> \
     --requests <requests.json>
   ```

## Mandatory Verification Before Packing

Run Python + Node verification against `/tmp/obs-web-out`:

1. **Free-tier limits:** Total file count `< 20_000` and largest single file `< 25 * 1024 * 1024` bytes.
2. **Pre-baked freshness (`web.json`):**
   - `web.json` stores pre-baked API responses under `"answers"` (NOT `"prebaked"`).
   - `commit` equals the exact target SHA; zero stale commander keys (e.g. `Tam, Mindful First-Year`).
   - Load pre-baked `GET /api/ratings/tam?players=6\n` and `GET /api/ratings/chulane?players=6\n` via `entry["path"]` (keys follow `f"{method} {target}\n{body}"`) and verify `updated`, `counts.rated`, `counts.sorted_out`, and known cards match the commit.
3. **Archive integrity:**
   - Iterate `web.json["archives"]` (list of dicts with `"path"`) and verify every entry SHA-256.
   - Inspect ZIP entries inside `fest/wissen-*.bin`: remember `fest/wissen-*.bin` includes `data/research/*` alongside `data/ratings/*`, so always scope rating-file freshness checks strictly to `data/ratings/` to avoid false alarms on `data/research/*`.
4. **Worker & Access guard:**
   - Test root `site_worker.js` locally (`node --test tests/js/site_worker_access.test.mjs`): `/` serves `shell.html`, `/web.json` returns 200, unknown routes return English 404, and Access JWT verification fails closed (`403`, `Cache-Control: no-store`) when `ACCESS_TEAM_DOMAIN` / `ACCESS_AUD` are set.
5. **Privacy & E30 hygiene:**
   - Zero physical storage locations, zero PLAY/SIMULATE stubs, zero credentials or private emails.
   - Scan all text files outside `runtime/` (upstream Pyodide emits `/home/pyodide` and `/home/web_user`) for `/home/`, `/Users/`, and personal email domains — expect 0 hits.

## Pack & Hosting Checklist

1. Pack with `tar -C /tmp/obs-web-out -czf <out>.tar.gz .` and record exact byte size plus `sha256sum <out>.tar.gz`.
2. Remove temporary `/tmp/obs-web-out`.
3. Hosting on Cloudflare uses **Workers Static Assets + Cloudflare Access** (Free Tier, 0 EUR) via root `wrangler.jsonc` (`run_worker_first: true`, `site_worker.js`). Always enable Cloudflare Access before any Owner-authorized upload.
