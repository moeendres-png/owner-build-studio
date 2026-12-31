"""Read-only table-readiness lookup against static ``data/cards/xmage_card_facts.json``.

Owner Build Studio has zero XMage JVM or ``commander_lab`` dependency (E30). To flag whether
a card is supported at the CPL PLAY table, this module reads the exported static card-facts
JSON file synced after each CPL XMage repin. Missing or unreadable facts return ``UNKNOWN``,
never ``OK`` and never ``0``.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

CARD_FACTS_SCHEMA_VERSION = "xmage-card-facts-1.0.0"

_ROOT = Path(__file__).resolve().parents[2]
CARD_FACTS_PATH = _ROOT / "data" / "cards" / "xmage_card_facts.json"
_LARGE_FACTS_CACHE_MIN_BYTES = 262_144


class CardReadinessStatus(StrEnum):
    """Static table-engine coverage status for one card name."""

    OK = "OK"
    NO_CARD_FACTS = "NO_CARD_FACTS"
    KNOWN_MISSING_IN_XMAGE = "KNOWN_MISSING_IN_XMAGE"


def engine_lookup_key(name: str) -> str:
    """Casefolded, accent-free card lookup key matching XMage ASCII spelling."""
    if name.isascii():
        return name.lower()
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def fact_name_index(names: set[str], aliases: object) -> dict[str, str]:
    """Index exact names, unambiguous front faces, and validated explicit aliases."""
    index = {engine_lookup_key(name): name for name in sorted(names)}
    fronts: dict[str, set[str]] = {}
    for name in names:
        if " // " in name:
            fronts.setdefault(engine_lookup_key(name.split(" // ")[0]), set()).add(name)
    for key, targets in fronts.items():
        if len(targets) == 1:
            index.setdefault(key, next(iter(targets)))
    if not isinstance(aliases, dict):
        raise ValueError("card facts aliases must be a mapping")
    seen_aliases: dict[str, str] = {}
    for alias, target in aliases.items():
        if not isinstance(alias, str) or not isinstance(target, str) or target not in names:
            raise ValueError("card facts alias has an invalid target")
        key = engine_lookup_key(alias)
        if key in seen_aliases and seen_aliases[key] != target:
            raise ValueError("card facts alias maps to conflicting targets")
        seen_aliases[key] = target
        index.setdefault(key, target)
    return index


def apply_retained_lookup(
    index: dict[str, str], cards: dict[str, object], retained: object
) -> None:
    """Restore prior canonical keys where any competing fresh fact is identical."""
    if not isinstance(retained, dict):
        raise ValueError("retained lookup must be a mapping")
    for key, target in retained.items():
        if (
            not isinstance(key, str)
            or engine_lookup_key(key) != key
            or not isinstance(target, str)
            or target not in cards
        ):
            raise ValueError("retained lookup has an invalid target")
        existing = index.get(key)
        if existing is not None and cards[existing] != cards[target]:
            raise ValueError("retained lookup conflicts with a fresh engine fact")
        index[key] = target


@dataclass(frozen=True)
class _FactsIndex:
    facts_keys: frozenset[str]
    missing_keys: frozenset[str]
    ambiguous_keys: frozenset[str]
    engine_commit: str | None


def _parse_facts_index(facts_path: Path) -> _FactsIndex:
    facts_payload = json.loads(facts_path.read_text(encoding="utf-8"))
    if facts_payload.get("schema_version") != CARD_FACTS_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported card facts schema in {facts_path}: {facts_payload.get('schema_version')}"
        )
    cards_map = facts_payload.get("cards", {})
    if not isinstance(cards_map, dict) or not all(isinstance(name, str) for name in cards_map):
        raise ValueError("card facts cards must be a mapping")
    index = fact_name_index(set(cards_map), facts_payload.get("aliases", {}))
    apply_retained_lookup(index, cards_map, facts_payload.get("retained_lookup", {}))
    missing_list = facts_payload.get("missing", [])
    ambiguous = facts_payload.get("ambiguous", [])
    if not isinstance(missing_list, list) or not all(
        isinstance(name, str) for name in missing_list
    ):
        raise ValueError("card facts missing names must be a list")
    if not isinstance(ambiguous, list) or not all(isinstance(name, str) for name in ambiguous):
        raise ValueError("card facts ambiguous names must be a list")
    raw_commit = facts_payload.get("engine_commit")
    engine_commit = raw_commit if isinstance(raw_commit, str) and raw_commit.strip() else None
    return _FactsIndex(
        facts_keys=frozenset(index),
        missing_keys=frozenset(engine_lookup_key(name) for name in missing_list),
        ambiguous_keys=frozenset(engine_lookup_key(name) for name in ambiguous),
        engine_commit=engine_commit,
    )


@lru_cache(maxsize=8)
def _cached_facts_index(
    resolved_path: Path, dev: int, ino: int, mtime_ns: int, size: int
) -> _FactsIndex:
    return _parse_facts_index(resolved_path)


def _facts_index_for(facts_path: Path) -> _FactsIndex:
    resolved = facts_path.resolve()
    stat = resolved.stat()
    if stat.st_size < _LARGE_FACTS_CACHE_MIN_BYTES:
        return _parse_facts_index(resolved)
    return _cached_facts_index(resolved, stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)


class TableCardData:
    """Read-only lookup table over ``xmage_card_facts.json``."""

    def __init__(self, facts_path: Path = CARD_FACTS_PATH) -> None:
        index = _facts_index_for(facts_path)
        self._facts_keys = index.facts_keys
        self._missing_keys = index.missing_keys
        self._ambiguous_keys = index.ambiguous_keys
        self.engine_commit = index.engine_commit
        self.card_count = len(index.facts_keys)

    def status_of(self, name: str) -> CardReadinessStatus:
        key = engine_lookup_key(name)
        if key in self._ambiguous_keys:
            return CardReadinessStatus.NO_CARD_FACTS
        if key in self._facts_keys:
            return CardReadinessStatus.OK
        if key in self._missing_keys:
            return CardReadinessStatus.KNOWN_MISSING_IN_XMAGE
        return CardReadinessStatus.NO_CARD_FACTS
