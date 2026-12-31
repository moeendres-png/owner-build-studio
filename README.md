# Owner Build Studio

Owner-only standalone Commander BUILD Studio for **Chulane, Teller of Tales** (E31 baseline) and **Tam, the Possibility** (E29 equal target).

## Scope & Separation (E30)

This repository is part of a strict three-way split:

- **`owner-build-studio` (this repo, public; the web version stays behind the Owner's sign-in):** Commander deck building, Owner collection management, model ratings (`data/ratings/`), card understanding (`data/card_understanding/`), deck guides, playstyles, purchase lists with Richtwert guide prices, and the static Cloudflare Workers web bundle. Zero PLAY, SIMULATE, XMage, or Java code.
- **`commander-playtest-lab` (CPL, public):** PLAY, SIMULATE, XMage engine bridge, pilots, and sealed qualification. Decks from `owner-build-studio` enter CPL PLAY strictly as exported text lists (`1 Card Name` per line). Engine card coverage here is read-only via `data/cards/xmage_card_facts.json`.
- **`deckbuild-studio` (DBS, private, Friends):** Friends' BUILD-only studio with its own fixed collection. Collections are never mixed between `owner-build-studio` and `deckbuild-studio`.

## Local Setup & Verification

```bash
python3 -m venv /tmp/venv-obs
/tmp/venv-obs/bin/pip install -e ".[dev]"

# Lint & format
/tmp/venv-obs/bin/ruff check src tests
/tmp/venv-obs/bin/ruff format --check src tests

# Unit tests
/tmp/venv-obs/bin/pytest -q tests/unit

# Start local BUILD server against a scratch data directory
OWNER_BUILD_STUDIO_DATA=/tmp/obs-store \
  /tmp/venv-obs/bin/python -m owner_build_studio serve --host 127.0.0.1 --port 8765
```

## Where older documents live

Code and data notes name some documents and scripts that are not in this repository (for example
`docs/STUDIO_DECKBUILDER.md` or `docs/analysis-reports/…`), and issue numbers such as `#1637`. They
belong to `commander-playtest-lab`, where this Studio was split off.

## Documents and data

`docs/README.md` lists the documents. `data/` holds everything BUILD reads plus the research and provenance behind the ratings; the web build takes its share from there (`scripts/build_web.py`).

## Governance

Binding rules for all contributors and agents live in [AGENTS.md](AGENTS.md).
