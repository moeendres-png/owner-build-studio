"""The web build needs nothing but this repository and the public card file."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import urllib.request
from pathlib import Path

import pytest

from owner_build_studio import data_report, decks, import_all, repo_import
from owner_build_studio.store import StudioStore

ROOT = Path(__file__).resolve().parents[2]
TAM = "Tam, the Possibility"


def _build_web():
    spec = importlib.util.spec_from_file_location(
        "build_web_under_test", ROOT / "scripts/build_web.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_repository_holds_every_input_of_from_repo() -> None:
    files = repo_import.RepoFiles.discover(ROOT / "data" / "research")
    assert files.collection_dir and files.corpus_dir and files.tagger_bulk
    assert files.roles and files.edhrec_parts and files.playgroup_parts
    counts = {
        name: len(list((files.corpus_dir / name).glob("*.json")))
        for name, _ in repo_import.CORPUS_FOLDERS
    }
    assert all(counts.values()), counts
    assert sum(counts.values()) == 10_551


def test_every_script_named_in_the_app_exists() -> None:
    named = {
        name
        for path in (ROOT / "src").rglob("*")
        if path.suffix in {".py", ".js", ".html"}
        for name in re.findall(r"scripts/\w+\.py", path.read_text(encoding="utf-8"))
    }
    assert named
    assert not [name for name in sorted(named) if not (ROOT / name).is_file()]


def test_tam_starter_deck_keeps_the_cards_that_are_not_owned(tmp_path: Path) -> None:
    text = (ROOT / "data/decks/tam_current.txt").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if re.match(r"\d+ ", line)]
    cards = tmp_path / "oracle-cards-20261231100212.jsonl"
    cards.write_text(
        "".join(
            json.dumps(
                {
                    "object": "card",
                    "id": f"00000000-0000-4000-8000-{index:012d}",
                    "oracle_id": f"10000000-0000-4000-8000-{index:012d}",
                    "name": line.split(" ", 1)[1],
                    "layout": "normal",
                    "type_line": "Legendary Creature" if index == 0 else "Artifact",
                    "oracle_text": "",
                    "color_identity": list("WUBRG") if index == 0 else [],
                    "legalities": {"commander": "legal"},
                    "games": ["paper"],
                }
            )
            + "\n"
            for index, line in enumerate(lines)
        ),
        encoding="utf-8",
    )
    from owner_build_studio import catalog, importers

    book = tmp_path / "collection.xlsx"
    repo_import.build_inventory_workbook(ROOT / "data/research/collection_1655", book)
    store = StudioStore.open(tmp_path / "store")
    try:
        importers.import_inventory_workbook(store, book)
        catalog.import_scryfall_oracle(store, cards)
        owned = store.connection.execute("SELECT count(*) FROM inventory").fetchone()[0]
        before = data_report.data_report(store)
        found = decks.resolve_repo_baseline_cards(store, "repo:tam_current", [TAM])
        assert sum(card.quantity for card in found) == 100
        assert import_all._seed_repo_deck(store, TAM)["cards"] == 100
        # Listing a card in a deck does not make it part of the collection.
        assert store.connection.execute("SELECT count(*) FROM inventory").fetchone()[0] == owned
        assert store.count("card") > owned
        after = data_report.data_report(store)
        assert after["collection"] == before["collection"]
        assert after["collection"]["identities"] == owned
        assert after["rulings"] == before["rulings"]
        assert after["roles"] == before["roles"]
    finally:
        store.close()


def test_card_file_is_fetched_once_and_carries_its_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = _build_web()
    entry = {
        "jsonl_download_uri": "https://data.scryfall.io/oracle-cards/oracle-cards-20261231100212.jsonl.gz",
        "updated_at": "2026-12-31T10:02:12.114+00:00",
    }
    asked: list[str] = []

    def answer(request: urllib.request.Request, timeout: int) -> io.BytesIO:
        asked.append(request.full_url)
        return io.BytesIO(json.dumps(entry).encode() if "api." in request.full_url else b"cards")

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    for _ in range(2):
        path, date = web.latest_card_file(tmp_path)
        assert (path.read_bytes(), date) == (b"cards", "2026-12-31")
    assert asked == [web.SCRYFALL_BULK, entry["jsonl_download_uri"], web.SCRYFALL_BULK]


@pytest.mark.parametrize(
    "arguments",
    (
        [],
        ["--store", "x"],
        ["--from-repo", "--data-date", "2026-12-31"],
        ["--store", "x", "--from-repo"],
    ),
)
def test_unclear_origin_is_refused(arguments: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build_web.py", *arguments])
    with pytest.raises(SystemExit) as stopped:
        _build_web().main()
    assert stopped.value.code == 2


def test_private_text_is_refused_in_the_database_and_the_data_files() -> None:
    build_web = _build_web()
    build_web._refuse_private_text("fine", b"\x00\xffcard text, press@example.org")
    address = "someone" + "@" + "gmail.com"
    for content in (b"\x00\xff /home/" + b"someone/x", address.encode()):
        with pytest.raises(SystemExit):
            build_web._refuse_private_text("bad", content)
