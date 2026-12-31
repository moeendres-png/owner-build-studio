"""Build the static Cloudflare Workers web version of Owner Build Studio.

Owner Build Studio runs in the browser via Python/WebAssembly (Pyodide, ``web/``). This script
packs the 7 BUILD pages (+ ``curated_view/index.html``), Python package sources, repository BUILD
data, a privacy-scrubbed SQLite store split into SHA-256-verified gzipped chunks, and pre-baked
first-load API answers into ``--out`` (default: ``./dist-web``).

Nothing is uploaded or deployed here. Hosting and Access-first instructions live in ``docs/WEB.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
STATIC = ROOT / "src" / "owner_build_studio" / "static"
CHULANE = "Chulane, Teller of Tales"
TAM = "Tam, the Possibility"

TAM_EVIDENCE = "data/research/tam_evidence_20261211"
SCRYFALL_BULK = "https://api.scryfall.com/bulk-data/oracle-cards"

PAGES = (
    "tisch.html",
    "index.html",
    "bewertungen.html",
    "tierliste.html",
    "decks.html",
    "daten.html",
)
OTHER_PAGES = ("theme_sources.html",)

# Repository data read at runtime by BUILD routes.
DATA = (
    "data/card_understanding",
    "data/cards/structural_role_profiles.json",
    "data/cards/xmage_card_facts.json",
    "data/deck_guides",
    "data/decks",
    "data/meta/spellbook_combos.json",
    "data/playstyles",
    "data/ratings",
    "data/research/chulane_rubric_v2_20261118",
    "data/research/chulane_rubric_v4_20261204",
    "data/research/deckbuilder_1655/spellbook_shell_templates.json",
    TAM_EVIDENCE,
)
DATA_PATTERNS = ("data/research/deckbuilder_1655/mtgjson_printings_1655_*.jsonl",)

# Read requests sent via POST.
COMPUTE = ("POST /api/strength", "POST /api/recommendations")
# Date-dependent or random responses are never pre-baked.
NEVER_PREPARED = ("/api/data-report", "/api/corpus-audit", "/api/sample-hand")
# Extra slow GET endpoints to pre-bake alongside recorded requests.
MORE_REQUESTS = ({"method": "GET", "target": "/api/ratings/tam?players=6", "body": ""},)

PRICE_TABLES = (
    "tam_price_snapshot",
    "tam_price_eur",
    "tam_price_print",
    "tam_cardmarket_guide",
    "tam_cardmarket_guide_snapshot",
    "tam_cardmarket_guide_print",
)

STARTER_DECK_IDS = frozenset({"chulane-current", "tam-current"})
STARTER_DECK_NOTES = frozenset(
    {
        "",
        "Repo-Startdeck aus chulane_current.txt",
        "Repo-Startdeck aus tam_current.txt",
    }
)
KNOWN_LOCATION_MARKERS = (
    "location:a_box",
    "location:l_box",
    "location:m_box",
    "A Box",
    "L Box",
    "M Box",
)
_GENERIC_LOCATION_NAMES = frozenset(
    {"", "Unbekannt / nicht direkt belegt", "Standort unbekannt", "Unknown"}
)

_USERNAME_PATH_RE = re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+/")
_PRIVATE_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@(?:gmail|googlemail|yahoo|outlook|hotmail|icloud|proton|gmx|web)\.[A-Za-z]{2,}",
    re.IGNORECASE,
)

PART_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = 25 * 1024 * 1024  # Cloudflare Workers static assets single-file limit
MAX_FILES = 20_000
MAX_FILES_DROPPED = 1000
PAGE_BYTES = 16384


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Output:
    """Target directory; immutable hashed assets live under ``fest/``."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def write(self, name: str, data: bytes) -> None:
        if len(data) >= MAX_FILE_BYTES:
            raise SystemExit(
                f"{name}: {len(data)} bytes exceeds Cloudflare limit (< {MAX_FILE_BYTES})"
            )
        target = self.folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def write_kept(self, stem: str, suffix: str, data: bytes) -> dict[str, object]:
        digest = sha256(data)
        name = f"fest/{stem}-{digest[:16]}{suffix}"
        self.write(name, data)
        return {"path": name, "sha256": digest, "packed": len(data)}


# -- pinned Pyodide runtime --------------------------------------------------------------------


def _extract_bundle_runtime(bundle_path: Path) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Read verified ``runtime/*`` and unpacked ``site/*`` files from an existing web tarball."""
    runtime: dict[str, bytes] = {}
    site: dict[str, bytes] = {}
    with tarfile.open(bundle_path, "r:*") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            clean = member.name.lstrip("./")
            if clean.startswith("runtime/"):
                extracted = tar.extractfile(member)
                if extracted is not None:
                    runtime[clean.removeprefix("runtime/")] = extracted.read()
            elif clean.startswith("fest/programm-") and clean.endswith(".bin"):
                extracted = tar.extractfile(member)
                if extracted is not None:
                    with zipfile.ZipFile(io.BytesIO(extracted.read())) as archive:
                        for item in archive.namelist():
                            if item.startswith("site/") and not item.endswith("/"):
                                site[item] = archive.read(item)
    return runtime, site


def runtime_files(
    cache: Path, runtime_bundle: Path | None = None
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Load pinned Pyodide runtime and Python site-packages, verifying every runtime SHA-256."""
    lock = json.loads((WEB / "runtime.lock.json").read_text(encoding="utf-8"))
    cache.mkdir(parents=True, exist_ok=True)

    if runtime_bundle is not None:
        bundled_runtime, bundled_site = _extract_bundle_runtime(runtime_bundle)
        expected_runtime = {
            entry["url"].rsplit("/", 1)[-1]: entry["sha256"]
            for entry in lock["files"]
            if not entry["url"].endswith(".whl")
        }
        for name, expected_sha in expected_runtime.items():
            data = bundled_runtime.get(name)
            if data is None:
                raise SystemExit(f"{name}: missing from runtime bundle {runtime_bundle}")
            if sha256(data) != expected_sha:
                raise SystemExit(f"{name}: SHA-256 does not match web/runtime.lock.json")
        if not bundled_site:
            raise SystemExit(f"No unpacked site/ packages found in {runtime_bundle}")
        return bundled_runtime, bundled_site

    found: dict[str, bytes] = {}
    for entry in lock["files"]:
        name = entry["url"].rsplit("/", 1)[-1]
        held = cache / name
        if not held.is_file():
            with urllib.request.urlopen(entry["url"]) as response:
                held.write_bytes(response.read())
        data = held.read_bytes()
        if sha256(data) != entry["sha256"]:
            raise SystemExit(f"{name}: SHA-256 does not match web/runtime.lock.json")
        found[name] = data
    return (
        {name: data for name, data in found.items() if not name.endswith(".whl")},
        site_files(found),
    )


# -- fresh store from the repository ------------------------------------------------------------


def latest_card_file(cache: Path) -> tuple[Path, str]:
    """Today's public card facts (Scryfall ``oracle_cards`` bulk file) and their date."""
    headers = {"User-Agent": "owner-build-studio/1.0", "Accept": "application/json"}
    about = urllib.request.Request(SCRYFALL_BULK, headers=headers)
    with urllib.request.urlopen(about, timeout=60) as response:
        entry = json.loads(response.read())
    url = str(entry["jsonl_download_uri"])
    cache.mkdir(parents=True, exist_ok=True)
    held = cache / url.rsplit("/", 1)[-1]
    if not held.is_file():
        part = held.with_name(held.name + ".part")
        with (
            urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=120
            ) as response,
            part.open("wb") as target,
        ):
            shutil.copyfileobj(response, target)
        part.replace(held)
    return held, str(entry["updated_at"])[:10]


def seed_store(folder: Path, cards: Path) -> None:
    """Fill ``folder`` from the repository data and ``cards``: both starter decks, no user state."""
    from owner_build_studio import import_all
    from owner_build_studio.__main__ import main as studio
    from owner_build_studio.store import StudioStore
    from owner_build_studio.tam_evidence_import import import_tam_evidence_datasets

    command = ["--data", str(folder), "import-all", "--commander", CHULANE]
    if studio([*command, "--from-repo", "--scryfall", str(cards)]):
        raise SystemExit("import-all --from-repo failed")
    store = StudioStore.open(folder)
    try:
        import_tam_evidence_datasets(store, ROOT / TAM_EVIDENCE, commander_name=TAM)
        seeded = import_all._seed_repo_deck(store, TAM)
        if seeded.get("cards") != 100:
            raise SystemExit(f"Tam starter deck is incomplete: {seeded}")
        store.compact()
    finally:
        store.close()


# -- SQLite store hygiene & chunking -----------------------------------------------------------


def packed_store(source: Path, target: Path) -> None:
    """Create a compact copy with 16 KiB pages and DELETE journal mode for OPFS reads."""
    with contextlib.closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute(f"PRAGMA page_size={PAGE_BYTES}")
        db.execute("VACUUM INTO ?", (str(target),))
    with contextlib.closing(sqlite3.connect(target)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Packed SQLite store failed integrity_check")
        db.execute("PRAGMA journal_mode=DELETE")


def strip_web_private_data(database: Path) -> tuple[str, ...]:
    """Delete physical storage locations from the web SQLite store and VACUUM away freed pages."""
    found: set[str] = set()
    with contextlib.closing(sqlite3.connect(database)) as db:
        for loc_id, loc_name in db.execute(
            "SELECT DISTINCT location_id, location_name FROM card_location"
        ):
            if loc_id and str(loc_id).strip():
                found.add(str(loc_id).strip())
            name = str(loc_name).strip() if loc_name else ""
            if len(name) >= 3 and name not in _GENERIC_LOCATION_NAMES:
                found.add(name)
        db.execute("DELETE FROM card_location")
        db.commit()
        db.execute("VACUUM")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Scrubbed SQLite store failed integrity_check")
        db.execute("PRAGMA journal_mode=DELETE")
    return tuple(sorted(found))


IMPORT_TIMESTAMP_COLUMNS: tuple[tuple[str, str], ...] = (
    ("source", "imported_at"),
    ("deck", "created_at"),
    ("deck_revision", "created_at"),
    ("playgroup_card_atlas", "created_at"),
    ("playgroup_card_atlas", "updated_at"),
    ("playgroup_final_zone", "created_at"),
    ("playgroup_top_commander", "created_at"),
)


def normalize_web_timestamps(database: Path, data_date: str) -> None:
    """Normalize import-clock columns to ``data_date`` while keeping source provenance intact."""
    stamp = f"{data_date}T00:00:00Z"
    with contextlib.closing(sqlite3.connect(database)) as db:
        tables = {
            str(row[0]) for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table, column in IMPORT_TIMESTAMP_COLUMNS:
            if table in tables:
                db.execute(f'UPDATE "{table}" SET "{column}" = ?', (stamp,))
        db.commit()
        db.execute("VACUUM")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Normalized SQLite store failed integrity_check")
        db.execute("PRAGMA journal_mode=DELETE")


def _contains_location(value: object, markers: list[str]) -> str | None:
    if isinstance(value, dict):
        if "location_id" in value:
            loc_id = value.get("location_id")
            if loc_id not in (None, "", "location:unknown"):
                return f"location_id={loc_id!r}"
        for key, item in value.items():
            if hit := _contains_location(item, markers):
                return hit
            if isinstance(key, str):
                for marker in markers:
                    if marker in key:
                        return marker
    elif isinstance(value, list):
        for item in value:
            if hit := _contains_location(item, markers):
                return hit
    elif isinstance(value, str):
        for marker in markers:
            if marker in value:
                return marker
    return None


def _refuse_private_text(name: str, content: bytes) -> None:
    """Refuse a user name in a path or a private e-mail address; quick byte checks come first."""
    if (b"/home/" in content or b"/Users/" in content) and (
        m := _USERNAME_PATH_RE.search(content.decode("utf-8", errors="ignore"))
    ):
        raise SystemExit(f"Username path leak in {name}: {m.group(0)!r}")
    if b"@" in content and (
        m := _PRIVATE_EMAIL_RE.search(content.decode("utf-8", errors="ignore"))
    ):
        raise SystemExit(f"Private email leak in {name}: {m.group(0)!r}")


def verify_no_private_data(folder: Path, database: Path, removed_markers: tuple[str, ...]) -> None:
    """Fail closed if storage locations, private emails, username paths, or >= 25 MB files exist."""
    with contextlib.closing(sqlite3.connect(database)) as db:
        remaining = int(db.execute("SELECT count(*) FROM card_location").fetchone()[0])
    if remaining:
        raise SystemExit(f"card_location still contains {remaining} rows")
    markers = sorted({*KNOWN_LOCATION_MARKERS, *removed_markers})
    raw_db = database.read_bytes()
    for marker in markers:
        if marker.encode("utf-8") in raw_db:
            raise SystemExit(f"Storage location marker found in web SQLite store: {marker!r}")

    # The archives in the package are compressed, so their content is checked at its source.
    _refuse_private_text("the web store", raw_db)
    for name, content in data_files().items():
        _refuse_private_text(name, content)

    fest = folder / "fest"
    if fest.is_dir():
        for path in sorted(fest.glob("antwort-*.json")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            try:
                payload: object = json.loads(text)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, (dict, list, str)):
                if isinstance(payload, dict) and payload.get("schema") == "studio-allocation-1":
                    if payload.get("locations_known") is not False:
                        raise SystemExit(f"Unexpected locations_known flag in {path.name}")
                    for card in (payload.get("cards") or {}).values():
                        if isinstance(card, dict) and "locations" in card:
                            raise SystemExit(f"Storage location list found in {path.name}")
                if hit := _contains_location(payload, markers):
                    raise SystemExit(f"Storage location leaked in {path.name}: {hit}")
            else:
                for marker in markers:
                    if marker in text:
                        raise SystemExit(f"Storage location leaked in {path.name}: {marker!r}")

    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        if path.stat().st_size >= MAX_FILE_BYTES:
            raise SystemExit(f"Oversized bundle asset (>= 25 MB): {path.relative_to(folder)}")
        if path.suffix in {".bin", ".wasm", ".zip", ".woff2", ".gz", ".png", ".jpg"}:
            continue
        _refuse_private_text(str(path.relative_to(folder)), path.read_bytes())


def refuse_private_state(database: Path, *, allow_prices: bool = False) -> None:
    """Refuse stores containing personal working state (drafts, marks, notes, or price tables)."""
    from owner_build_studio import state_export

    with contextlib.closing(sqlite3.connect(database)) as db:
        rows = {name: count for name, count in state_export._user_row_counts(db).items() if count}
        check_tables = list(state_export.NOT_EXPORTED)
        if not allow_prices:
            check_tables.extend(PRICE_TABLES)
        existing_tables = {
            str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for name in check_tables:
            if name not in existing_tables:
                continue
            if count := int(db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]):
                rows[name] = count
        non_starter_notes = int(
            db.execute(
                "SELECT count(*) FROM deck_revision "
                "WHERE NOT (deck_id IN ('chulane-current', 'tam-current') "
                "AND note IN ('', 'Repo-Startdeck aus chulane_current.txt', "
                "'Repo-Startdeck aus tam_current.txt'))"
            ).fetchone()[0]
        )
        if non_starter_notes:
            rows["deck_revision.note"] = non_starter_notes
        decks = [str(row[0]) for row in db.execute("SELECT deck_id FROM deck")]

    starter_count = len(decks)
    if set(decks) <= STARTER_DECK_IDS and starter_count <= len(STARTER_DECK_IDS):
        for name in ("deck", "deck_branch", "deck_revision"):
            if rows.get(name) == starter_count:
                del rows[name]
        if "deck_revision" not in rows:
            rows.pop("deck_revision_card", None)
    if rows or not (set(decks) <= STARTER_DECK_IDS):
        raise SystemExit(
            f"Store contains non-starter working state ({rows or decks}); use a clean seeded store."
        )


def store_parts(out: Output, database: Path) -> dict[str, object]:
    parts: list[dict[str, object]] = []
    at = 0
    digest = hashlib.sha256()
    with database.open("rb") as handle:
        while chunk := handle.read(PART_BYTES):
            digest.update(chunk)
            entry = out.write_kept(
                f"daten-{len(parts):02d}", ".bin", gzip.compress(chunk, 9, mtime=0)
            )
            parts.append({**entry, "at": at, "bytes": len(chunk)})
            at += len(chunk)
    return {
        "version": digest.hexdigest()[:16],
        "bytes": at,
        "packed": sum(int(str(part["packed"])) for part in parts),
        "parts": parts,
    }


# -- prepared answers --------------------------------------------------------------------------


@contextlib.contextmanager
def traced_tables() -> Iterator[set[str]]:
    """Record every SQLite table read inside this block."""
    seen: set[str] = set()
    original = sqlite3.connect

    def watch(action: int, first: str | None, *_: object) -> int:
        if action == sqlite3.SQLITE_READ and first:
            seen.add(first)
        return sqlite3.SQLITE_OK

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection: sqlite3.Connection = original(*args, **kwargs)
        connection.set_authorizer(watch)
        return connection

    sqlite3.connect = connect  # type: ignore[assignment]
    try:
        yield seen
    finally:
        sqlite3.connect = original


def groups_of(tables: set[str]) -> list[str]:
    from owner_build_studio import cache

    return sorted(
        {
            "sources" if name == "source" else cache.TABLE_GROUP[name].value
            for name in tables
            if name in cache.TABLE_GROUP
        }
    )


class Studio:
    """In-process ASGI runner over a temporary SQLite store."""

    def __init__(self, folder: Path) -> None:
        os.environ["OWNER_BUILD_STUDIO_DATA"] = str(folder)
        os.environ["STUDIO_WEB_SECTIONS"] = str(folder / "no-prepared-sections.json")
        if str(WEB) not in sys.path:
            sys.path.insert(0, str(WEB))
        import backend

        self.backend = backend
        backend.STORE = folder
        backend.start("{}", False)

    def ask(self, method: str, target: str, body: str = "") -> tuple[int, dict[str, str], bytes]:
        headers = json.dumps({"content-type": "application/json", "x-studio": "1"})
        status, answer_headers, answer, _ = asyncio.run(
            self.backend.handle(method, target, headers, body.encode("utf-8"))
        )
        return status, json.loads(answer_headers), answer

    def traced(self, call: Callable[[], Any]) -> tuple[Any, list[str]]:
        from owner_build_studio import cache

        cache.invalidate()
        with traced_tables() as tables:
            result = call()
        return result, groups_of(tables)


def fill_user_tables(studio: Studio) -> None:
    """Populate representative user tables in a scratch copy so read tracing catches them."""
    with contextlib.closing(sqlite3.connect(studio.backend.STORE / "studio.sqlite3")) as db:
        cards = [str(row[0]) for row in db.execute("SELECT card_id FROM card LIMIT 3")]
        rev_row = db.execute(
            "SELECT deck_id, revision_id FROM deck_branch WHERE deck_id = 'chulane-current' LIMIT 1"
        ).fetchone()
        if rev_row is None:
            rev_row = db.execute("SELECT deck_id, revision_id FROM deck_branch LIMIT 1").fetchone()
    if len(cards) < 3 or rev_row is None:
        return
    deck_id, revision = str(rev_row[0]), str(rev_row[1])
    writes = [
        ("PUT", f"/api/cards/{cards[0]}/favorite", {"favorite": True}),
        ("PUT", f"/api/cards/{cards[1]}/labels", {"labels": ["Probe"]}),
        ("PUT", f"/api/decks/{deck_id}/labels", {"labels": ["Probe"]}),
        ("PUT", "/api/strength/profiles/Probe", {"settings": {}}),
        (
            "PUT",
            f"/api/decks/{deck_id}/branches/main/draft",
            {"base_revision_id": revision, "cards": [{"card_id": cards[2]}]},
        ),
    ]
    for method, target, body in writes:
        status, _, answer = studio.ask(method, target, json.dumps(body))
        if status >= 400:
            raise SystemExit(f"{method} {target}: {status} {answer[:300]!r}")


def prepare(
    out: Output, database: Path, requests: list[dict[str, str]]
) -> tuple[dict[str, object], dict[str, object]]:
    """Pre-bake API responses and slow data-report sections with exact read-group provenance."""
    if str(WEB) not in sys.path:
        sys.path.insert(0, str(WEB))
    import backend

    from owner_build_studio.store import StudioStore

    homes = backend.section_homes()
    wanted = [
        item
        for item in [*requests, *MORE_REQUESTS]
        if (item["method"] == "GET" or f"{item['method']} {item['target']}" in COMPUTE)
        and not item["target"].startswith(NEVER_PREPARED)
    ]

    def section(name: str, folder: Path) -> Any:
        store = StudioStore.open(folder)
        try:
            by_store = name in {
                "_commanders",
                "gc_band_crosstab",
                "compute_store_signal_rate_alarms",
            }
            return json.loads(
                json.dumps(getattr(homes[name], name)(store if by_store else store.connection))
            )
        finally:
            store.close()

    answers: dict[str, dict[str, object]] = {}
    sections: dict[str, dict[str, Any]] = {}
    reads: dict[str, set[str]] = {}
    with tempfile.TemporaryDirectory() as scratch:
        for filled in (False, True):
            folder = Path(scratch) / ("filled" if filled else "fresh")
            folder.mkdir()
            shutil.copyfile(database, folder / "studio.sqlite3")
            studio = Studio(folder)
            if filled:
                fill_user_tables(studio)
            for item in wanted:
                key = f"{item['method']} {item['target']}\n{item['body']}"

                def call(
                    item: dict[str, str] = item, studio: Studio = studio
                ) -> tuple[int, dict[str, str], bytes]:
                    return studio.ask(item["method"], item["target"], item["body"])

                (status, headers, body), groups = studio.traced(call)
                reads.setdefault(key, set()).update(groups)
                if filled or status != 200:
                    continue
                entry = out.write_kept("antwort", ".json", body)
                answers[key] = {"path": entry["path"], "type": headers["content-type"]}
            for name in homes:

                def compute(name: str = name, folder: Path = folder) -> Any:
                    return section(name, folder)

                value, groups = studio.traced(compute)
                reads.setdefault(name, set()).update(groups)
                if not filled:
                    sections[name] = {"value": value}
    if unanswered := sorted(set(reads) - set(answers) - set(homes)):
        print(
            f"{len(unanswered)} recorded requests without a prepared answer:",
            *unanswered,
            sep="\n  ",
        )
    for key, answer in answers.items():
        answer["reads"] = sorted(reads[key])
    for name, entry in sections.items():
        entry["reads"] = sorted(reads.get(name, set()))
    return dict(answers), dict(sections)


def free_port() -> int:
    with contextlib.closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def recorded_requests(database: Path) -> list[dict[str, str]]:
    """Record live read requests across all BUILD pages in headless Chrome."""
    from urllib.parse import quote

    pages = [
        *PAGES,
        *(f"{page}?commander={quote(TAM)}" for page in PAGES),
    ]
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "store"
        folder.mkdir()
        shutil.copyfile(database, folder / "studio.sqlite3")
        port = free_port()
        environment = {
            **os.environ,
            "OWNER_BUILD_STUDIO_DATA": str(folder),
            "PYTHONPATH": str(ROOT / "src"),
        }
        server = subprocess.Popen(
            [sys.executable, "-m", "owner_build_studio", "serve", "--port", str(port)],
            env=environment,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(120):
                with contextlib.suppress(OSError), urllib.request.urlopen(f"{base}/api/decks"):
                    break
                time.sleep(0.5)
            result = Path(scratch) / "requests.json"
            subprocess.run(
                ["node", str(WEB / "record.mjs"), base, str(result), *pages],
                check=True,
                cwd=scratch,
                env=environment,
            )
            loaded: list[dict[str, str]] = json.loads(result.read_text(encoding="utf-8"))
            return loaded
        finally:
            server.terminate()
            server.wait(timeout=30)


# -- code, data and pages ----------------------------------------------------------------------


def zipped(files: dict[str, bytes]) -> bytes:
    """Create a reproducible ZIP archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name])
    return buffer.getvalue()


def git(*arguments: str) -> str:
    done = subprocess.run(["git", *arguments], cwd=ROOT, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def tracked(*names: str) -> list[Path]:
    """Files tracked in Git under ``names``."""
    listed = git("ls-files", "-z", "--", *names).split("\0")
    return [ROOT / name for name in sorted(listed) if name]


def data_files() -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for name in (*DATA, *DATA_PATTERNS):
        paths = tracked(name)
        if not paths:
            raise SystemExit(f"{name} is missing from git-tracked repository data")
        found.update({path.relative_to(ROOT).as_posix(): path.read_bytes() for path in paths})
    return found


def source_files() -> dict[str, bytes]:
    found = {
        path.relative_to(ROOT).as_posix(): path.read_bytes()
        for path in tracked("src/owner_build_studio")
        if not path.is_relative_to(STATIC)
    }
    # StaticFiles requires the folder to exist; static assets are served by Workers Assets.
    found["src/owner_build_studio/static/.keep"] = b""
    return found


def site_files(runtime: dict[str, bytes]) -> dict[str, bytes]:
    """Unpack wheel dependencies into ``site/``."""
    found: dict[str, bytes] = {}
    for name, data in runtime.items():
        if not name.endswith(".whl"):
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as wheel:
            for item in wheel.namelist():
                if not item.endswith("/"):
                    found[f"site/{item}"] = wheel.read(item)
    return found


def compiled(files: dict[str, bytes], runtime_folder: Path) -> dict[str, bytes]:
    """Precompile Python modules with the exact pinned Pyodide runtime."""
    with tempfile.TemporaryDirectory() as scratch:
        given, made = Path(scratch) / "in.zip", Path(scratch) / "out.zip"
        given.write_bytes(zipped(files))
        subprocess.run(
            ["node", str(WEB / "compile.mjs"), str(runtime_folder), str(given), str(made)],
            check=True,
        )
        with zipfile.ZipFile(made) as archive:
            return {
                name: archive.read(name) for name in archive.namelist() if not name.endswith("/")
            }


def with_shim(name: str, data: bytes) -> bytes:
    text = data.decode("utf-8")
    if text.count("<head>") != 1 or text.count("</head>") != 1:
        raise SystemExit(f"{name}: unexpected <head> structure")
    text = text.replace("<head>", '<head>\n<script src="/shim.js"></script>', 1)
    text = text.replace("</head>", '<link rel="stylesheet" href="/shim.css">\n</head>', 1)
    return text.encode("utf-8")


def write_pages(out: Output) -> None:
    paths = {
        path.relative_to(STATIC).as_posix(): path
        for path in tracked(STATIC.relative_to(ROOT).as_posix())
    }
    for name, path in paths.items():
        if name == "curated_view/index.html":
            continue
        data = path.read_bytes()
        if name.endswith(".html"):
            data = with_shim(name, data)
        out.write(name, data)

    from owner_build_studio import curated_snapshot

    page = curated_snapshot.comparison_page()
    out.write("curated_view/index.html", page if isinstance(page, bytes) else page.encode("utf-8"))

    for name in (
        "shell.html",
        "shell_web.js",
        "shell_web.css",
        "shim.js",
        "shim.css",
        "worker.js",
        "slots.js",
        "store_fs.js",
        "icon.svg",
        "app.webmanifest",
        "_headers",
        "robots.txt",
    ):
        out.write(name, (WEB / name).read_bytes())


def header_rules(text: str) -> list[dict[str, object]]:
    """Parse Cloudflare ``_headers`` rules for optional Pages ``_worker.js`` packaging."""
    rules: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            rules.append({"path": line.strip(), "set": [], "drop": []})
        elif line.strip().startswith("!"):
            rules[-1]["drop"].append(line.strip()[1:].strip())
        else:
            name, _, value = line.strip().partition(":")
            rules[-1]["set"].append([name.strip(), value.strip()])
    return rules


def pages_zip(folder: Path) -> bytes:
    """Package output folder as a Cloudflare Pages ZIP with embedded ``_worker.js``."""
    files = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and path.name != "_headers"
    }
    worker = (ROOT / "site_worker.js").read_text(encoding="utf-8")
    empty = "const HEADER_RULES = [];"
    if worker.count(empty) != 1:
        raise SystemExit("site_worker.js: HEADER_RULES placeholder missing")
    rules = json.dumps(header_rules((folder / "_headers").read_text(encoding="utf-8")))
    files["404.html"] = b"<!doctype html><title>404</title><p>Not found</p>"
    files["_worker.js"] = worker.replace(empty, f"const HEADER_RULES = {rules};").encode()
    if len(files) > MAX_FILES_DROPPED:
        raise SystemExit(f"{len(files)} files exceeds Pages drag-and-drop limit (1000)")
    return zipped(files)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument(
        "--store",
        type=Path,
        help="freshly seeded Studio data directory containing studio.sqlite3",
    )
    origin.add_argument(
        "--from-repo",
        action="store_true",
        help="seed a fresh store from this repository and today's Scryfall card file",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "dist-web",
        help="empty target directory (default: ./dist-web)",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(tempfile.gettempdir()) / "obs-web-runtime",
        help="cache directory for downloaded Pyodide runtime and wheels",
    )
    parser.add_argument(
        "--runtime-bundle",
        type=Path,
        help="optional existing verified web bundle tar.gz to reuse pinned runtime/ and site/ offline",
    )
    parser.add_argument(
        "--data-date", help="card catalog date (YYYY-MM-DD); only with --store, where it is needed"
    )
    parser.add_argument(
        "--requests",
        type=Path,
        help="JSON list of page requests to pre-bake (reused if present, written if absent)",
    )
    parser.add_argument(
        "--allow-prices",
        action="store_true",
        help="allow Richtwert price tables in the packed store (refused by default)",
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="allow building while the git working tree has uncommitted edits",
    )
    parser.add_argument(
        "--zip",
        type=Path,
        help="optional output path (outside repository) for a Cloudflare Pages ZIP",
    )
    args = parser.parse_args()
    if bool(args.store) != bool(args.data_date):
        parser.error("--data-date belongs to --store; --from-repo takes the date of the card file")

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))

    if args.zip and args.zip.resolve().is_relative_to(ROOT):
        raise SystemExit("--zip must point outside the repository")
    folder: Path = args.out.resolve()
    if folder.is_relative_to(ROOT) and folder != (ROOT / "dist-web").resolve():
        raise SystemExit("--out inside the repository is only allowed for ./dist-web")
    if args.from_repo and folder == (ROOT / "dist-web").resolve() and folder.exists():
        shutil.rmtree(folder)  # the ignored output of an earlier build
    if folder.exists() and any(folder.iterdir()):
        raise SystemExit(f"{folder} is not empty")
    if not args.allow_dirty and git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(
            "Working tree has uncommitted tracked changes (commit or pass --allow-dirty)"
        )

    folder.mkdir(parents=True, exist_ok=True)
    out = Output(folder)

    runtime_core, site_pkgs = runtime_files(args.cache, args.runtime_bundle)
    for name, data in runtime_core.items():
        out.write(f"runtime/{name}", data)

    with tempfile.TemporaryDirectory() as scratch:
        database = Path(scratch) / "studio.sqlite3"
        seeded, data_date = args.store, args.data_date
        if args.from_repo:
            cards, data_date = latest_card_file(args.cache)
            seeded = Path(scratch) / "seeded"
            seed_store(seeded, cards)
        packed_store(seeded / "studio.sqlite3", database)
        refuse_private_state(database, allow_prices=args.allow_prices)
        removed_locations = strip_web_private_data(database)
        normalize_web_timestamps(database, data_date)
        requests = (
            json.loads(args.requests.read_text(encoding="utf-8"))
            if args.requests and args.requests.is_file()
            else recorded_requests(database)
        )
        if args.requests and not args.requests.is_file():
            args.requests.write_text(json.dumps(requests, indent=1), encoding="utf-8")
        answers, sections = prepare(out, database, requests)
        store = store_parts(out, database)
        write_pages(out)

        from owner_build_studio import cache

        code = compiled(
            {**site_pkgs, **source_files(), "backend.py": (WEB / "backend.py").read_bytes()},
            folder / "runtime",
        )
        code["web_sections.json"] = json.dumps(sections, ensure_ascii=False).encode("utf-8")
        archives = [
            out.write_kept("programm", ".bin", zipped(code)),
            out.write_kept("wissen", ".bin", zipped(data_files())),
        ]
        config: dict[str, object] = {
            "commit": git("rev-parse", "HEAD"),
            "pages": [*PAGES, *OTHER_PAGES],
            "groups": sorted([*(group.value for group in cache.Group), "sources"]),
            "compute": list(COMPUTE),
            "language": {"key": "studio.workspace.language", "first": "en"},
            "database": {**store, "date": data_date},
            "archives": archives,
            "answers": answers,
        }
        config["build"] = sha256(json.dumps(config, sort_keys=True).encode("utf-8"))[:16]
        out.write("web.json", json.dumps(config, ensure_ascii=False).encode("utf-8"))
        verify_no_private_data(folder, database, removed_locations)

    files = [path for path in folder.rglob("*") if path.is_file()]
    if len(files) > MAX_FILES:
        raise SystemExit(f"{len(files)} files exceeds Cloudflare Workers limit ({MAX_FILES})")
    if args.zip:
        args.zip.write_bytes(pages_zip(folder))
    total = sum(path.stat().st_size for path in files)
    print(
        json.dumps(
            {
                "files": len(files),
                "bytes": total,
                "answers": len(answers),
                "store_packed": store["packed"],
                "build": config["build"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
