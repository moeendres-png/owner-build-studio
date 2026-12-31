"""Architectural, API, data-provenance, Richtwert-price, and privacy contracts for Owner Build Studio."""

from __future__ import annotations

import ast
import gzip
import hashlib
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from owner_build_studio import (
    _tam_guide,
    builder,
    decks,
    doctor,
    rating_board,
    sources,
    tam_prices,
)
from owner_build_studio.store import StudioStore
from owner_build_studio.table_readiness import CardReadinessStatus, TableCardData
from owner_build_studio.web import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
PKG_ROOT = REPO_ROOT / "src" / "owner_build_studio"

FORBIDDEN_ROUTE_PREFIXES = (
    "/api/play",
    "/api/games",
    "/api/simulations",
    "/api/experiments",
    "/api/campaigns",
    "/api/friends",
    "/api/play-decks",
    "/api/outcomes",
    "/api/table",
    "/api/engine-check",
    "/api/engine/missing-cards",
)


def test_zero_commander_lab_imports_in_package() -> None:
    """Pure BUILD package must never import commander_lab anywhere under src/owner_build_studio/."""
    offenders: list[tuple[str, int, str]] = []
    for py_file in sorted(PKG_ROOT.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "commander_lab" or alias.name.startswith("commander_lab."):
                        offenders.append((py_file.name, node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mod = node.module or ""
                if mod == "commander_lab" or mod.startswith("commander_lab."):
                    offenders.append((py_file.name, node.lineno, mod))
    assert not offenders, f"Forbidden commander_lab imports found: {offenders}"


def test_source_register_names_only_files_of_this_repository() -> None:
    """A repository path shown as a reference must exist here, not in the former home of BUILD."""
    missing = [
        (source.source_id, url)
        for source in sources.list_sources()
        for url in source.reference_urls
        if url.startswith(("src/", "docs/")) and not (REPO_ROOT / url).is_file()
    ]
    assert not missing, f"Source register names missing files: {missing}"


def test_zero_play_simulate_bridge_routes_on_app(tmp_path: Path) -> None:
    """FastAPI app exposes zero PLAY, SIMULATE, Friends-table, or engine-bridge routes."""
    app = create_app(tmp_path)
    paths = [getattr(route, "path", "") for route in app.routes]
    forbidden = [
        path
        for path in paths
        if any(
            path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_ROUTE_PREFIXES
        )
    ]
    assert not forbidden, f"Unexpected PLAY/SIM/Bridge routes mounted: {forbidden}"

    with TestClient(app) as client:
        status_resp = client.get("/api/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert "bridge_qualification" not in status_data

        report_resp = client.get("/api/data-report")
        assert report_resp.status_code == 200
        report_data = report_resp.json()
        assert "bridge_qualification" not in report_data


def test_ratings_endpoints_rfc9110_gzip_and_cache(tmp_path: Path) -> None:
    """RFC 9110 negotiated GZip + bounded serialized-bytes cache work on /api/ratings/{deck}."""
    store = StudioStore.open(tmp_path)
    store.close()
    app = create_app(tmp_path)

    for deck in ("chulane", "tam"):
        # Verify board_json_bytes returns identical cached buffers on repeat call
        raw1, gz1 = rating_board.board_json_bytes(deck, 6, tmp_path, mutation_epoch=1)
        raw2, gz2 = rating_board.board_json_bytes(deck, 6, tmp_path, mutation_epoch=1)
        assert raw1 is raw2
        assert gz1 is gz2
        assert gzip.decompress(gz1) == raw1
        assert len(gz1) < len(raw1)

        with TestClient(app) as client:
            gz_resp = client.get(
                f"/api/ratings/{deck}?players=6",
                headers={"Accept-Encoding": "gzip"},
            )
            assert gz_resp.status_code == 200
            assert gz_resp.headers.get("content-encoding") == "gzip"
            assert "Accept-Encoding" in gz_resp.headers.get("vary", "")
            payload_gz = gz_resp.json()

            plain_resp = client.get(
                f"/api/ratings/{deck}?players=6",
                headers={"Accept-Encoding": "gzip;q=0"},
            )
            assert plain_resp.status_code == 200
            assert plain_resp.headers.get("content-encoding") is None
            assert "Accept-Encoding" in plain_resp.headers.get("vary", "")
            payload_plain = plain_resp.json()

            assert payload_gz == payload_plain
            assert payload_plain["counts"]["rated"] > 0
            # Prices must never feed ratings payloads
            payload_keys = set(payload_plain.keys())
            assert not any("price" in k.lower() or "eur" in k.lower() for k in payload_keys)


def test_chulane_e31_and_tam_baselines_and_guides_load_honestly(tmp_path: Path) -> None:
    """Chulane E31 baseline, Tam starter reference, guides, and static table readiness load cleanly."""
    # Chulane E31 baseline
    chulane_txt = REPO_ROOT / "data" / "decks" / "chulane_current.txt"
    chulane_json = json.loads(
        (REPO_ROOT / "data" / "decks" / "deckbau" / "chulane_current.json").read_text(
            encoding="utf-8"
        )
    )
    assert decks.repo_deck_file_for_commander(["Chulane, Teller of Tales"]) == chulane_txt
    assert sum(int(c["quantity"]) for c in chulane_json["cards"]) == 100
    chulane_names = {c["oracle_name"] for c in chulane_json["cards"]}
    for added in (
        "Augur of Autumn",
        "Avacyn's Pilgrim",
        "Beast Within",
        "Cultivate",
        "Hydroid Krasis",
        "Path to Exile",
    ):
        assert added in chulane_names, f"Missing E31 added card: {added}"
    for removed in (
        "Erdwal Illuminator",
        "Mechanized Production",
        "Open the Armory",
        "Shimmer Dragon",
        "Tangletrove Kelp",
        "Tezzeret, Betrayer of Flesh",
    ):
        assert removed not in chulane_names, f"Stale pre-E31 card still present: {removed}"

    # Tam starter/reference baseline with transparent provenance (never fabricated ownership)
    tam_txt = REPO_ROOT / "data" / "decks" / "tam_current.txt"
    tam_json = json.loads(
        (REPO_ROOT / "data" / "decks" / "deckbau" / "tam_current.json").read_text(encoding="utf-8")
    )
    assert decks.repo_deck_file_for_commander(["Tam, the Possibility"]) == tam_txt
    assert sum(int(c["quantity"]) for c in tam_json["cards"]) == 100
    assert tam_json["status"] == "starter_reference"
    assert tam_json["commander"]["commanders"] == ["Tam, the Possibility"]
    assert tam_json["provenance"]["reference_id"] == "draftsim-b3"
    assert "STARTER_REFERENCE" in tam_txt.read_text(encoding="utf-8")

    # Deck guides (Chulane + Tam exported cleanly from _tam_guide.py)
    chulane_guide = json.loads(
        (REPO_ROOT / "data" / "deck_guides" / "guides" / "chulane.json").read_text(encoding="utf-8")
    )
    assert chulane_guide["commander"] == ["Chulane, Teller of Tales"]

    tam_guide = json.loads(
        (REPO_ROOT / "data" / "deck_guides" / "guides" / "tam.json").read_text(encoding="utf-8")
    )
    expected_sha = hashlib.sha256(_tam_guide.JSON_TEXT.encode("utf-8")).hexdigest()
    assert tam_guide["commander"] == ["Tam, the Possibility"]
    assert tam_guide["status"] == "starter_reference"
    assert tam_guide["provenance"]["source_sha256"] == expected_sha
    assert (REPO_ROOT / "data" / "deck_guides" / "guides" / "tam.md").is_file()

    # Static read-only table readiness (zero JVM / zero commander_lab)
    table = TableCardData()
    assert table.card_count > 20_000
    assert table.status_of("Sol Ring") is CardReadinessStatus.OK
    assert table.status_of("Chulane, Teller of Tales") is CardReadinessStatus.OK
    assert table.status_of("Tam, the Possibility") is CardReadinessStatus.OK
    assert table.status_of("Definitely Not A Real Magic Card 9999") is (
        CardReadinessStatus.NO_CARD_FACTS
    )
    assert builder.sim_readiness_available() is True

    # Doctor check passes on initialized scratch store
    store = StudioStore.open(tmp_path)
    store.close()
    report = doctor.run_doctor(tmp_path)
    assert report["status"] == doctor.STATUS_OK


def test_richtwert_price_caps_and_unknown_never_zero() -> None:
    """Chulane purchase caps (5 EUR creatures / 2 EUR non-creatures) and unknown != 0 EUR hold."""
    assert tam_prices.CHULANE_CREATURE_CAP_CENTS == 500
    assert tam_prices.CHULANE_OTHER_CAP_CENTS == 200
    assert tam_prices.chulane_budget_cap_cents("Creature — Elf Druid") == 500
    assert tam_prices.chulane_budget_cap_cents("Legendary Artifact Creature — Golem") == 500
    assert tam_prices.chulane_budget_cap_cents("Instant") == 200
    assert tam_prices.chulane_budget_cap_cents("Enchantment") == 200
    # Missing type line is unknown (None), never 0
    assert tam_prices.chulane_budget_cap_cents(None) is None
    assert tam_prices.chulane_budget_cap_cents("") is None
    # Missing/invalid price parses to None, never 0 cents
    assert tam_prices._cents(None) is None
    assert tam_prices._cents("") is None
    assert tam_prices._cents("0") is None
    assert tam_prices._cents("0.00") is None
    assert tam_prices._cents("4.50") == 450
    assert "Richtwert" in tam_prices.NOTICE


def test_privacy_and_file_size_limits() -> None:
    """Every repo file stays < 25 MB and contains zero username paths or private emails."""
    max_bytes = 25 * 1024 * 1024
    oversized: list[tuple[str, int]] = []
    for path in REPO_ROOT.rglob("*"):
        if ".git" in path.parts or not path.is_file():
            continue
        size = path.stat().st_size
        if size >= max_bytes:
            oversized.append((str(path.relative_to(REPO_ROOT)), size))
    assert not oversized, f"Files >= 25 MB violate Cloudflare asset limit: {oversized}"

    path_re = re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+/")
    email_re = re.compile(
        r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@(?:gmail|googlemail|yahoo|outlook|hotmail|icloud|proton|gmx|web)\.[A-Za-z]{2,}",
        re.IGNORECASE,
    )
    leaks: list[tuple[str, str, str]] = []
    for base in (REPO_ROOT / "src", REPO_ROOT / "tests", REPO_ROOT / "data"):
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix in {".woff2", ".png", ".jpg", ".bin", ".gz"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for m in path_re.finditer(text):
                leaks.append((str(path.relative_to(REPO_ROOT)), "username_path", m.group(0)))
            for m in email_re.finditer(text):
                leaks.append((str(path.relative_to(REPO_ROOT)), "private_email", m.group(0)))
    assert not leaks, f"Privacy leaks found: {leaks[:20]}"
