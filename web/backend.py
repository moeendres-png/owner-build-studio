"""Owner Build Studio inside the browser (Pyodide): the ASGI adapter for the static web build.

The page sends requests to ``handle`` instead of a local server. It runs
``owner_build_studio.web.create_app`` single-threaded and reports after every request which
SQLite table groups changed so the frame knows which pre-baked or cached answers remain valid.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote

STORE = Path(os.environ.get("OWNER_BUILD_STUDIO_DATA", "/store"))
SECTIONS = Path(os.environ.get("STUDIO_WEB_SECTIONS", "/app/web_sections.json"))
DATABASE = "studio.sqlite3"


def _single_thread() -> None:
    """Browser Python has no threads: execute worker calls inline and skip background warm-up."""
    import anyio.to_thread

    async def run_in_place(func: Callable[..., object], *args: object, **_: object) -> object:
        return func(*args)

    anyio.to_thread.run_sync = run_in_place  # type: ignore[assignment]
    threading.Thread.start = lambda self: None  # type: ignore[method-assign]


def database_counter() -> int:
    """SQLite's file change counter (header bytes 24..28); 0 if the file is absent."""
    try:
        with (STORE / DATABASE).open("rb") as handle:
            return int.from_bytes(handle.read(28)[24:28], "big")
    except OSError:
        return 0


SOURCES = "sources"


class Versions:
    """Per-table-group revision counter (0 = packed state), raised whenever a request writes."""

    def __init__(self, known: dict[str, int], counter: int | None) -> None:
        from owner_build_studio import cache

        names = [*(group.value for group in cache.Group), SOURCES]
        self.values = {name: int(known.get(name, 0)) for name in names}
        self.counter = database_counter()
        if counter is not None and counter != self.counter:
            self.raise_groups(self.values)

    def raise_groups(self, groups: object) -> None:
        now = int(time.time())
        for group in list(cast("dict[str, int]", groups)):
            self.values[group] = max(self.values[group] + 1, now)

    @staticmethod
    def _generations() -> tuple[dict[str, int], int | None]:
        from owner_build_studio import cache

        state = cache._states.get(str(STORE / DATABASE))
        if state is None:
            return {}, None
        return (
            {group.value: number for group, number in state.gen.items()},
            None if state.anchor is None else state.anchor[1],
        )

    def before(self) -> dict[str, int]:
        return self._generations()[0]

    def after(self, before: dict[str, int]) -> None:
        counter = database_counter()
        if counter == self.counter:
            return
        self.counter = counter
        now, anchor = self._generations()
        if not before or anchor != counter:
            self.raise_groups(self.values)
            return
        written = {group: 1 for group, number in now.items() if before.get(group) != number}
        if "import" in written:
            written[SOURCES] = 1
        self.raise_groups(written)

    def report(self) -> dict[str, object]:
        return {"counter": self.counter, "values": dict(self.values)}


def anchor_cache() -> None:
    """Anchor the cache state to the current SQLite counter so the first write is tracked."""
    from owner_build_studio import cache
    from owner_build_studio.store import StudioStore

    store = StudioStore.open(STORE)
    try:
        cache.cached(store, ("web_anchor",), lambda: b"")
    finally:
        store.close()


_versions: Versions | None = None
_app: Any = None
_packed_store = False
_wrapped = False


def section_homes() -> dict[str, Any]:
    """Slow date-independent sections of the data report pre-computed by scripts/build_web.py."""
    from owner_build_studio import corpus_audit, data_report, gc_band, signals

    return {
        "_roles": data_report,
        "_commanders": data_report,
        "_corpus": data_report,
        "_audit_counts": corpus_audit,
        "gc_band_crosstab": gc_band,
        "compute_store_signal_rate_alarms": signals,
    }


def _prepared_sections() -> None:
    """Serve pre-computed data-report sections while their underlying tables remain unchanged."""
    global _wrapped
    if _wrapped or not SECTIONS.is_file():
        return
    _wrapped = True
    prepared = json.loads(SECTIONS.read_text(encoding="utf-8"))

    def wrap(name: str, original: Callable[..., object]) -> Callable[..., object]:
        entry = prepared[name]
        # The report passes the usual commander explicitly; that is still the prepared section.
        defaults = {key: p.default for key, p in inspect.signature(original).parameters.items()}

        def section(*args: object, **kwargs: object) -> object:
            given = {k: v for k, v in kwargs.items() if v is not None and v != defaults.get(k)}
            assert _versions is not None
            if (
                _packed_store
                and not given
                and all(_versions.values[group] == 0 for group in entry["reads"])
            ):
                return entry["value"]
            return original(*args, **kwargs)

        return section

    for name, home in section_homes().items():
        if name in prepared:
            setattr(home, name, wrap(name, getattr(home, name)))


def start(known_json: str, packed_store: bool) -> str:
    """Open the store and initialize the FastAPI ASGI app."""
    global _app, _versions, _packed_store
    from owner_build_studio.web import create_app

    _packed_store = packed_store
    known = json.loads(known_json)
    _versions = Versions(known.get("values", {}), known.get("counter"))
    anchor_cache()
    _versions.after({})
    _prepared_sections()
    _app = create_app(STORE)
    return json.dumps(_versions.report())


async def _ask(
    method: str, target: str, headers: list[tuple[bytes, bytes]], body: bytes
) -> tuple[int, dict[str, str], bytes]:
    path, _, query = target.partition("?")
    status = 500
    answer_headers: dict[str, str] = {}
    parts: list[bytes] = []
    asked = False

    async def receive() -> dict[str, object]:
        nonlocal asked
        if asked:
            await asyncio.Event().wait()
        asked = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = int(message["status"])
            for key, value in message.get("headers", []):
                answer_headers[key.decode("latin-1").lower()] = value.decode("latin-1")
        elif message["type"] == "http.response.body":
            parts.append(bytes(message.get("body", b"")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(path),
        "raw_path": path.encode("latin-1"),
        "query_string": query.encode("latin-1"),
        "root_path": "",
        "headers": [(b"host", b"127.0.0.1"), *headers],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 80),
    }
    await cast("Callable[..., Awaitable[None]]", _app)(scope, receive, send)
    return status, answer_headers, b"".join(parts)


async def handle(
    method: str, target: str, headers_json: str, body: bytes
) -> tuple[int, str, bytes, str]:
    """Handle one page request and return status, headers JSON, response bytes, and versions JSON."""
    assert _versions is not None
    path = unquote(target.partition("?")[0])
    headers = [
        (key.lower().encode("latin-1"), str(value).encode("latin-1"))
        for key, value in json.loads(headers_json).items()
    ]
    before = _versions.before()
    try:
        status, answer_headers, answer = await _ask(method, target, headers, body)
    except Exception as error:
        print(f"studio-web {method} {path}: {type(error).__name__}: {error}", file=sys.stderr)
        status, answer_headers = 500, {"content-type": "application/json"}
        answer = b'{"detail":"Internal Studio error."}'
    _versions.after(before)
    return status, json.dumps(answer_headers), answer, json.dumps(_versions.report())


def export_user_state(target: str) -> str:
    from owner_build_studio import state_export
    from owner_build_studio.store import StudioStore

    store = StudioStore.open(STORE)
    try:
        result = state_export.export_state(store, Path(target))
    finally:
        store.close()
    return json.dumps(result, default=str)


def replace_user_state(source: str) -> str:
    """Replace browser-local user state from an export-state archive in a single transaction."""
    from owner_build_studio import state_export
    from owner_build_studio.store import StudioStore, ensure_scryfall_cards

    assert _versions is not None
    given = Path(source)
    content = state_export.read_state(given).content
    named = state_export._plan_cards(cast("dict[str, object]", content["tables"]))
    untouched: set[str] = set()
    store = StudioStore.open(STORE)
    try:

        def imported() -> tuple[int, int]:
            prices = store.connection.execute("SELECT COUNT(*) FROM tam_cardmarket_price")
            return store.count("card"), int(prices.fetchone()[0])

        sources, before = store.count("source"), imported()
        known = {
            f"scryfall:{row[0]}": str(row[1])
            for row in store.connection.execute("SELECT oracle_id, name FROM scryfall_card")
        }
        ensure_scryfall_cards(
            store, [card for card, (_, name) in named.items() if known.get(card) == name]
        )
        result = state_export.import_state(store, given, replace=True)
        untouched.add("meta")
        if imported() == before and not before[1]:
            untouched.add("import")
        if store.count("source") == sources:
            untouched.add(SOURCES)
    finally:
        store.close()
        _versions.counter = database_counter()
        _versions.raise_groups({name: 1 for name in _versions.values if name not in untouched})
        anchor_cache()
    return json.dumps(
        {"rows": result["rows"], "card_stubs": result["card_stubs"], "state": _versions.report()},
        default=str,
    )


_single_thread()
