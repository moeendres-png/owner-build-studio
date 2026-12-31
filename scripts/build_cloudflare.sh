#!/usr/bin/env bash
# What Cloudflare runs on every deploy (wrangler.jsonc): the web version from this checkout alone.
set -euo pipefail
cd "$(dirname "$0")/.."
venv="$(mktemp -d)/venv"
python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --disable-pip-version-check -e .
"$venv/bin/python" scripts/build_web.py --from-repo --requests web/requests.json
