"""Environment diagnostics for Owner Build Studio (``python -m owner_build_studio doctor``).

Pure BUILD-only diagnostics: verifies Python version, data directory isolation, SQLite store
integrity, static ``data/cards/xmage_card_facts.json`` table-readiness facts, model ratings,
card understanding, deck guides, and baseline decks. Zero Java or XMage bridge dependency.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from . import builder, ratings
from .store import DATABASE_NAME, SCHEMA_VERSION, _repository_root, studio_data_dir
from .table_readiness import CARD_FACTS_PATH

STATUS_OK = "OK"
STATUS_WARN = "WARN"
STATUS_FAIL = "FAIL"

DOCTOR_SCHEMA = "owner-build-studio-doctor-1"


def _check_python() -> dict[str, object]:
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 12)
    return {
        "name": "python",
        "status": STATUS_OK if ok else STATUS_FAIL,
        "detail": f"Python {v.major}.{v.minor}.{v.micro}",
        "remediation": "" if ok else "Install Python 3.12 or newer.",
    }


def _check_store(data_dir: Path) -> dict[str, object]:
    db_path = data_dir / DATABASE_NAME
    if not db_path.is_file():
        return {
            "name": "studio_store",
            "status": STATUS_WARN,
            "detail": f"Store database does not exist yet at {db_path.name} (initialized on first open).",
            "remediation": "Run import-all or open Studio to initialize the SQLite store.",
        }
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            meta = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        return {
            "name": "studio_store",
            "status": STATUS_FAIL,
            "detail": f"SQLite error: {exc}",
            "remediation": "Restore from a verified backup.",
        }
    if row is None or row[0] != "ok":
        return {
            "name": "studio_store",
            "status": STATUS_FAIL,
            "detail": f"SQLite integrity check failed: {row!r}",
            "remediation": "Restore from a verified backup.",
        }
    version = str(meta[0]) if meta else "unknown"
    return {
        "name": "studio_store",
        "status": STATUS_OK,
        "detail": f"SQLite store healthy (schema_version={version}, expected={SCHEMA_VERSION}).",
        "remediation": "",
    }


def _check_table_readiness() -> dict[str, object]:
    ok = builder.sim_readiness_available()
    return {
        "name": "table_readiness_facts",
        "status": STATUS_OK if ok else STATUS_FAIL,
        "detail": (
            f"Static table card facts readable ({CARD_FACTS_PATH.name})."
            if ok
            else f"Static table card facts missing or unreadable: {CARD_FACTS_PATH.name}"
        ),
        "remediation": "" if ok else "Sync data/cards/xmage_card_facts.json from CPL.",
    }


def _check_repo_data() -> dict[str, object]:
    root = _repository_root()
    required = [
        root / "data" / "ratings" / "manifest.json",
        root / "data" / "card_understanding" / "card_understanding_v4.jsonl",
        root / "data" / "deck_guides" / "guides" / "chulane.json",
        root / "data" / "deck_guides" / "guides" / "tam.json",
        root / "data" / "decks" / "chulane_current.txt",
        root / "data" / "decks" / "tam_current.txt",
        root / "data" / "playstyles" / "chulane.json",
        root / "data" / "playstyles" / "tam.json",
    ]
    missing = [str(p.relative_to(root)) for p in required if not p.is_file()]
    if missing:
        return {
            "name": "repo_data",
            "status": STATUS_FAIL,
            "detail": f"Missing BUILD data files: {', '.join(missing)}",
            "remediation": "Restore missing BUILD data assets in data/.",
        }
    return {
        "name": "repo_data",
        "status": STATUS_OK,
        "detail": f"All {len(required)} required BUILD data anchors present (ratings dir: {ratings.DATA_DIR.name}).",
        "remediation": "",
    }


def run_doctor(data_folder: str | Path | None = None) -> dict[str, object]:
    """Run BUILD-only environment diagnostics and return a structured report."""
    checks: list[dict[str, object]] = [
        _check_python(),
        _check_table_readiness(),
        _check_repo_data(),
    ]
    resolved_dir: Path | None = None
    try:
        resolved_dir = (
            Path(data_folder).expanduser().resolve()
            if data_folder is not None
            else studio_data_dir()
        )
        checks.append(_check_store(resolved_dir))
    except RuntimeError as exc:
        checks.append(
            {
                "name": "studio_store",
                "status": STATUS_WARN,
                "detail": str(exc),
                "remediation": "Set OWNER_BUILD_STUDIO_DATA=/path/to/store (outside the repo).",
            }
        )

    statuses = {str(item["status"]) for item in checks}
    overall = (
        STATUS_FAIL
        if STATUS_FAIL in statuses
        else (STATUS_WARN if STATUS_WARN in statuses else STATUS_OK)
    )
    return {
        "schema": DOCTOR_SCHEMA,
        "status": overall,
        "data_dir_configured": resolved_dir is not None,
        "checks": checks,
    }


def format_doctor_text(report: dict[str, object]) -> str:
    """Format a doctor report for terminal output."""
    lines = [f"Owner Build Studio Doctor: {report['status']}"]
    raw_checks = report.get("checks", [])
    if isinstance(raw_checks, list):
        for check in raw_checks:
            if not isinstance(check, dict):
                continue
            lines.append(f"  [{check.get('status')}] {check.get('name')}: {check.get('detail')}")
            rem = str(check.get("remediation") or "").strip()
            if rem:
                lines.append(f"         -> {rem}")
    return "\n".join(lines)


def main_doctor(data_folder: str | Path | None = None, *, as_json: bool = False) -> int:
    report = run_doctor(data_folder)
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_doctor_text(report))
    return 1 if report["status"] == STATUS_FAIL else 0
