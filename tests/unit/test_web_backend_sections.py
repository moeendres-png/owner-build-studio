"""The web version serves the pre-computed slow sections of the data report."""

from __future__ import annotations

import importlib
import json
import sqlite3
import sys
import threading
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import anyio.to_thread
import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_the_usual_commander_uses_the_prepared_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report names the commander explicitly; computing the audit again blocked the data page
    for minutes in the browser."""
    from owner_build_studio import corpus_audit

    # Importing the backend replaces both for the single-threaded browser; restore them afterwards.
    monkeypatch.setattr(threading.Thread, "start", threading.Thread.start)
    monkeypatch.setattr(anyio.to_thread, "run_sync", anyio.to_thread.run_sync)
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    monkeypatch.delitem(sys.modules, "backend", raising=False)
    backend = importlib.import_module("backend")
    sections = tmp_path / "web_sections.json"
    sections.write_text(
        json.dumps({"_audit_counts": {"value": {"prepared": True}, "reads": ["import"]}})
    )
    monkeypatch.setattr(
        corpus_audit,
        "_audit_counts",
        lambda db, *, commander=corpus_audit.COMMANDER_NAME: {"computed": commander},
    )
    versions = SimpleNamespace(values={"import": 0})
    monkeypatch.setattr(backend, "SECTIONS", sections)
    monkeypatch.setattr(backend, "_versions", versions)
    monkeypatch.setattr(backend, "_packed_store", True)
    monkeypatch.setattr(backend, "_wrapped", False)
    backend._prepared_sections()

    db = sqlite3.connect(":memory:")
    db.executescript(
        "CREATE TABLE source (source_id, snapshot_date); CREATE TABLE scryfall_card (source_id);"
    )
    today = date(2026, 12, 31)
    assert corpus_audit.corpus_audit(db, today=today)["prepared"] is True
    tam = corpus_audit.corpus_audit(db, today=today, commander="Tam, the Possibility")
    assert tam["computed"] == "Tam, the Possibility"
    versions.values["import"] = 1
    assert "computed" in corpus_audit.corpus_audit(db, today=today)
