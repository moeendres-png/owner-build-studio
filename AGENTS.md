# Owner Build Studio — Binding Rules for Every Agent

Authoritative governance for `moeendres-png/owner-build-studio`. Both frontier agents (**Claude** and **Gemini**) hold equal decision authority outside the Owner-only list (§7). Stable rules only: no SHAs, run IDs, prices, or session history.

## 1. Mission & Scope (E29, E30, E31)

Standalone, Owner-only Commander **BUILD** Studio for **Chulane, Teller of Tales** (E31 active baseline) and **Tam, the Possibility** (E29 equal target).

- **Pure BUILD:** Zero PLAY, zero SIMULATE, zero XMage runtime, zero Java, zero `commander_lab` dependency.
- **Strict E30 separation:**
  - `owner-build-studio` is for the Owner alone and holds the Owner's collection (`data/research/collection_1655/`).
  - `deckbuild-studio` is for the Owner's friends with its own fixed collection. Collections are **never** mixed.
  - `commander-playtest-lab` (CPL) hosts PLAY, SIMULATE, the XMage bridge, and sealed qualification. Decks move from `owner-build-studio` to CPL PLAY strictly as exported plain text lists (`1 Card Name` per line).
  - Engine table-readiness checks here are strictly read-only against static `data/cards/xmage_card_facts.json` (synced after CPL XMage repins).
- **UI language & targets:** English default (`/`), German toggleable; target viewports Desktop `2560x1440` and Mobile Galaxy A54 5G (`360x780@3x` & `412x915`); zero AI clichés or filler prose.

## 2. Data, Evidence & Ratings Semantics

- **Objective provenance:** Every datum carries its source, timestamp, and denominator; cohorts are never mixed or summed; source data stays bound to one commander.
- **Unknown is never 0:** A missing reading has no value and no tier (`UNKNOWN != 0`, `UNKNOWN != PASS`, `NOT_RUN != PASS`).
- **Model ratings (`data/ratings/`):** Labelled model readings produced by one written guide (0–100) for Chulane and Tam — not a measure of playing strength and not a qualification. Usage data is a separate view; neither enters the other.
- **Card Understanding (`data/card_understanding/`):** "Card Understanding (Model Judgement)" stays Chulane-only, without tier or rank.
- **Owner marks:** Favorites, exclusions, tags, and notes never enter or alter any computed rating, tier, or statistic.
- **Baselines & guides:** Never fabricate unowned inventory, unverified ratings, or qualification claims. Starter or reference lists carry explicit provenance.

## 3. Richtwert Guide Prices

- Prices exist **exclusively** for purchase lists (unowned cards, with sum, sorting, budget filter, and explicit Richtwert / guide-value label).
- Chulane purchase lists enforce caps of **5 € for creatures** and **2 € for non-creatures** (E26).
- Every price carries source and timestamp; a missing price is `unknown`, never `0 €`.
- Prices **never** feed suggestions, cut/swap logic, ratings, tier lists, rankings, or card understanding.
- Allowed sources must be listed in `src/owner_build_studio/sources.py` with access status `ok` or `ok_with_conditions`.
- **Cardmarket exception (Owner decision 2026-11-22):** Cardmarket's published price guide and singles product list may be downloaded despite `unclear` status **only on the Owner's explicit command**, at most once per file and day, with an honest `User-Agent`, stopping immediately on any HTTP status other than `200`, and never circumventing access protection; no Cardmarket web page is read, terms on automated retrieval remain unverified, and risk lies with the Owner. No purchase handling or paid APIs.

## 4. Privacy & Security

- **Strictly forbidden in repo, logs, tests, handoffs, and web bundles:** credentials, API keys, tokens, passwords (`LOCAL_ONLY`), private e-mail addresses, real names of private persons, machine identifiers, and local username paths (`/home/...`, `/Users/...`).
- **Public repository (Owner decision 2026-12-31):** Everything committed is readable by anyone.
- **Release (Owner decision 2026-12-31, E34 in `commander-playtest-lab`):** The Owner's own data that is not truly sensitive may be published and passed on: collection, box labels, decks, ratings, exports (the web bundle still carries no storage locations, see below).
- **Third-party data (Owner decision 2026-12-31, E35):** All data that is not explicitly sensitive may lie in the repository, also from EDHTop16, EDHREC and Archidekt. The Owner decided this after being told that these three sites forbid redistribution without permission (his words: `docs/research/THIRD_PARTY_TERMS_20261231.md`); it is no permission from them. `src/owner_build_studio/sources.py` keeps recording each source's terms and never a permission we do not have. Sites that forbid automated access are still not read (§7).
- **Data belongs where it is used (E35):** Everything BUILD needs for Chulane and Tam, research and provenance included, lies in this repository, so that Cloudflare builds straight from it. `commander-playtest-lab` keeps only what PLAY, SIMULATE, the engine and the qualification need.
- **Live PC DB:** Only the local program on the Owner's PC writes to the Owner's live database. Agents work exclusively on isolated scratch copies.
- **Web bundle hygiene:** Never include physical storage locations, local file paths, credentials, or personal data in any static web bundle. Every committed file and web asset must stay `< 25 MB` (Cloudflare Workers static asset limit).
- **No telemetry:** Outward requests are limited to public card images/data (without referrer or credentials) and explicitly allowed price fetches (§3).
- **Model/vendor naming:** New repository content names no AI model or vendor outside policy/agent/skill files (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.agents/`), dated provenance records, and commit trailers.

## 5. Git, PR & Self-Merge Gate

- **No direct pushes to `main`**, no force-push, no history rewrite, no `reset --hard`, no destructive branch deletion, no bypassing checks.
- Branch every change from `origin/main`; update via merge from `origin/main`. Commits and PRs use `Refs #N` (never `Closes #N`).
- **Self-merge requires on the exact PR head SHA:**
  1. All lint, format, unit, JS, and privacy checks PASS (`ruff check`, `ruff format --check`, `pytest`, `node --test`, privacy & `< 25 MB` checks).
  2. A **fresh-context review** (reviewer without author's working context) records `PASS` on the exact head SHA with commands run and zero open P1/P2 findings. After fixes, the reviewer checks the delta; pure formatting/wording deltas outside policy files need no second round.
  3. Bug fixes include a test that fails without the fix.
  4. No merge conflicts; after merge, read back the merge commit.
- Never skip, weaken, or delete a test or gate to get green.

## 6. Decision Authority

Both agents decide independently on architecture, features, UI/UX, refactoring, deletions, tests, CI, tooling, dependencies, documentation, and this file except §7.

## 7. Owner-Only Actions

Never execute without explicit Owner instruction:

- Publishing or uploading web versions (Cloudflare Workers/Pages), creating or modifying Cloudflare Access policies, or managing external hosting/domains.
- Paid services, new accounts, setting or rotating secrets/credentials.
- Creating, deleting, or changing visibility of repositories.
- Writing to the Owner's live PC database.
- Mixing collections with `deckbuild-studio`, purchase handling, or reading sites that forbid automated access.
- Weakening or bypassing the self-merge gate (§5), privacy rules (§4), or modifying this list.
