"""Guard: the authors in the Tam research data are pseudonyms."""

from __future__ import annotations

import json
import re
from pathlib import Path

_PSEUDONYM_RE = re.compile(r"author-\d{3}")
_TAM_DIR = Path("data/research/tam_evidence_20261211")


def _collect(node: object, found: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in {"author", "creator", "player"} and isinstance(value, str):
                found.append(value)
            _collect(value, found)
    elif isinstance(node, list):
        for value in node:
            _collect(value, found)


def test_tam_evidence_authors_are_pseudonymized() -> None:
    paths = sorted(_TAM_DIR.glob("*.json"))
    assert len(paths) == 22
    found: list[str] = []
    for path in paths:
        _collect(json.loads(path.read_text(encoding="utf-8")), found)
    assert len(found) == 484
    assert len(set(found)) >= 200
    assert all(_PSEUDONYM_RE.fullmatch(value) for value in found)
