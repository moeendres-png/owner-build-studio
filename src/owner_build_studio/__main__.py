"""Command line of the Studio store: ``python -m owner_build_studio <command>``."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import zlib
from collections import Counter
from pathlib import Path

from . import (
    catalog,
    decklist_import,
    importers,
    printings,
    research_import,
    roles,
    rulings,
    signals,
    tam_cardmarket,
    tam_prices,
    universe,
)
from .builder import list_commanders
from .data_report import data_report
from .decks import lab_snapshot, validate_revision
from .marks import import_owner_marks
from .queries import corpus_inclusion, legal_pool
from .store import BOUND_ELSEWHERE, LEGACY_COMMANDER, StudioStore

_SOURCE_DATA_COMMANDS = (
    "import-corpus-register",
    "import-decklists",
    "import-edhrec",
    "import-edhrec-cardrecs",
    "import-edhrec-delta",
    "import-edhrec-manifest",
    "import-hub",
)


# These importers commit file by file; all others write one transaction.
_PER_FILE_COMMANDS = ("import-edhrec-delta",)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="owner_build_studio", description=__doc__)
    parser.add_argument("--data", help="Studio data folder (default: from the environment)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "import-inventory",
        "import-corpus-register",
        "import-edhrec",
        "import-edhrec-cardrecs",
        "import-edhrec-delta",
        "import-hub",
    ):
        commands.add_parser(name).add_argument("path")
    printings_cmd = commands.add_parser(
        "import-printings",
        help="the collection workbook plus the images of its own printings, matched "
        "locally against a Scryfall default-cards bulk file",
    )
    printings_cmd.add_argument("path")
    printings_cmd.add_argument(
        "--bulk",
        required=True,
        help="Scryfall default-cards bulk file (or folder of its parts); the owned "
        "printings are matched locally, nothing is sent anywhere",
    )
    corpus_cards = commands.add_parser(
        "import-corpus-cards",
        help="source-deck card rows from one or several part files (one transaction)",
    )
    corpus_cards.add_argument("paths", nargs="+")
    corpus_cards.add_argument(
        "--allow-deck-move",
        action="store_true",
        help="a deck that an earlier import took from another part file now lives in this file",
    )
    tam_price_cmd = commands.add_parser(
        "import-tam-prices",
        help="TAM purchase approximations (#1637): only the fields prices.eur, prices.eur_foil "
        "and cardmarket_id of a local Scryfall bulk file, into the local store only (never "
        "committed); nothing is requested",
    )
    tam_price_cmd.add_argument("path", help="Scryfall bulk file or folder of its .jsonl parts")
    tam_price_cmd.add_argument(
        "--bulk-date",
        help="date of the bulk file (YYYY-MM-DD) when its file name carries none",
    )
    guide_cmd = commands.add_parser(
        "import-cardmarket-priceguide",
        help="TAM purchase prices (#1637): Cardmarket's published price guide (and singles "
        "product list) into the local store only; downloads both files once (a copy younger "
        "than 24 hours in the data folder is reused) unless --file is given; any HTTP status "
        "other than 200 stops",
    )
    guide_cmd.add_argument("--file", help="a price_guide_1.json downloaded before")
    guide_cmd.add_argument(
        "--products", help="the matching products_singles_1.json (only with --file)"
    )
    guide_cmd.add_argument("--date", help="date of the price guide (YYYY-MM-DD) without createdAt")
    csv_cmd = commands.add_parser(
        "import-tam-cardmarket-csv",
        help="TAM purchase prices (#1637): Cardmarket prices the Owner read, from a local "
        "Name;Preis;Datum file outside the repository, into the local store only",
    )
    csv_cmd.add_argument("deck_id", help="the stored TAM deck")
    csv_cmd.add_argument("path", help="the Name;Preis;Datum file")
    csv_cmd.add_argument("--branch", default="main")
    csv_cmd.add_argument(
        "--filters", default="DE/EX/EN+DE", help="filters the prices were read under"
    )
    scryfall = commands.add_parser("import-scryfall")
    scryfall.add_argument("path")
    scryfall_mode = scryfall.add_mutually_exclusive_group()
    scryfall_mode.add_argument("--disambiguation")
    scryfall_mode.add_argument(
        "--append-missing",
        action="store_true",
        help="add missing Oracle facts from a normalized card subset without relinking",
    )
    lab_deck = commands.add_parser("import-lab-deck")
    lab_deck.add_argument("path")
    lab_deck.add_argument("--deck-id")
    lab_deck.add_argument("--name")
    lab_deck.add_argument("--branch", default="main")
    selection = commands.add_parser("import-selection")
    selection.add_argument("path")
    selection.add_argument("--deck-id", required=True)
    selection.add_argument("--name", required=True)
    selection.add_argument("--commander", action="append", required=True)
    pool = commands.add_parser("pool")
    pool.add_argument("--commander", action="append", required=True)
    check = commands.add_parser("check")
    check.add_argument("revision_id")
    check.add_argument("--allow-unowned", action="store_true")
    export = commands.add_parser("export")
    export.add_argument("revision_id")
    export.add_argument("--out", required=True)
    inclusion = commands.add_parser("inclusion")
    inclusion.add_argument("card_name")
    inclusion.add_argument("--group")
    decklists = commands.add_parser(
        "import-decklists",
        help="complete public deck lists (normalized per-deck JSON files of one folder)",
    )
    decklists.add_argument("path")
    decklists.add_argument("--format", choices=("edhrec", "archidekt"), required=True)
    import_signals = commands.add_parser(
        "import-signals",
        help="usage signals for the strength index (EDHREC, Spellbook, tournament lists)",
    )
    import_signals.add_argument("folder")
    import_signals.add_argument(
        "--commander",
        required=True,
        help="commander the tournament and combo lists belong to (EDHREC signals carry "
        "their own); matched case-insensitively against the names the store knows",
    )
    import_signals.add_argument(
        "--append",
        action="store_true",
        help="only add and update rows; the default replaces every signal and commander "
        "the files write. A usable counted universe (decklist_universe:<source>:<bracket>) is "
        "still replaced as a whole, so rows of two snapshots never mix denominators; a "
        "refused universe is never deleted",
    )
    import_all = commands.add_parser(
        "import-all",
        help="one checked import: every importer in order, then the data report and a "
        "completeness table per layer",
    )
    import_all.add_argument("--commander", required=True)
    import_all.add_argument(
        "--inventory",
        help="the collection workbook (xlsx); with --from-repo it is built from the repo CSVs "
        "when not given",
    )
    import_all.add_argument(
        "--from-repo",
        action="store_true",
        help="import everything the repository holds under data/research (collection, "
        "corpus, roles, tagger roles, rulings, EDHREC observations, Playgroup atlas, signals); needs "
        "--scryfall; explicit file arguments replace the repo files of their step",
    )
    import_all.add_argument("--scryfall", help="public card facts file")
    import_all.add_argument("--roles", help="role file")
    import_all.add_argument(
        "--rulings",
        action="append",
        help="rulings file (repeatable; default: the curated files under data/research)",
    )
    import_all.add_argument(
        "--signals",
        action="append",
        help="folder of signal files (repeatable; default: every folder under data/research "
        "that holds signal files)",
    )
    import_all.add_argument("--decklists", help="folder of normalized deck list files")
    import_all.add_argument("--decklist-format", choices=("edhrec", "archidekt"), default="edhrec")
    import_all.add_argument("--marks", help="owner marks file")
    import_all.add_argument(
        "--tagger-roles", help="tagger bulk CSV (oracle_id, category, bulk_label)"
    )
    import_all.add_argument(
        "--force",
        action="store_true",
        help="let the tagger roles replace more than half of their scope's earlier claims; "
        'without it such a file only gives the warning "Warnung: Tagger-Rollen ...", changes '
        "nothing (exit code 0)",
    )
    import_all.add_argument(
        "--expect-pool",
        type=int,
        help="exit non-zero when the commander's legal pool has another size",
    )
    tagger_roles = commands.add_parser(
        "import-tagger-roles",
        help="roles from the tagger bulk CSV (oracle_id, category, bulk_label)",
    )
    tagger_roles.add_argument("path")
    tagger_roles.add_argument(
        "--force",
        action="store_true",
        help="replace even when more than half of the earlier claims of the scope go",
    )
    commands.add_parser(
        "relink-corpus",
        help="link source-deck cards to oracle ids by name and rebuild deck statistics",
    )
    commands.add_parser("profiles", help="list the stored deck-universe profiles")
    save_profile = commands.add_parser(
        "save-profile", help="store a deck-universe profile (which decks count)"
    )
    save_profile.add_argument("name")
    save_profile.add_argument("--platform", action="append", dest="platforms")
    save_profile.add_argument("--cohort", action="append", dest="cohorts")
    save_profile.add_argument("--commander", action="append", dest="commanders")
    save_profile.add_argument("--date-from")
    save_profile.add_argument("--date-to")
    save_profile.add_argument("--min-main-cards", type=int)
    save_profile.add_argument("--min-universe", type=int)
    save_profile.add_argument(
        "--must-contain",
        action="append",
        dest="must_contain",
        help="collection card every deck of the universe must contain (repeatable)",
    )
    delete_profile = commands.add_parser(
        "delete-profile", help="delete a stored deck-universe profile"
    )
    delete_profile.add_argument("name")
    universe_inclusion = commands.add_parser(
        "universe-inclusion", help="per-card deck counts over one deck universe"
    )
    universe_inclusion.add_argument("--profile")
    universe_inclusion.add_argument("--commander", default=LEGACY_COMMANDER)
    universe_inclusion.add_argument("--card", action="append", dest="cards")
    commander_help = (
        "commander this source data belongs to (default: the commander of the standard "
        "data packages); figures of two commanders are never counted together"
    )
    ranking_check_cmd = commands.add_parser(
        "ranking-check",
        help="objective quality figures for the strength-index ranking of one commander",
    )
    ranking_check_cmd.add_argument("--commander", default=LEGACY_COMMANDER)
    ranking_check_cmd.add_argument("--profile", help="saved strength settings profile name")
    ranking_check_cmd.add_argument(
        "--preset", help="built-in preset name (Ausgewogen, Commander-nah, Turniernah)"
    )
    ranking_check_cmd.add_argument("--json", action="store_true", help="print only the JSON report")
    bind = commands.add_parser(
        "bind-commander", help="bind all source data without a commander to this commander"
    )
    bind.add_argument("--commander", required=True)
    commands.add_parser("commanders", help="commanders with saved decks or source data")
    inclusion.add_argument("--commander", default=LEGACY_COMMANDER, help=commander_help)
    cohort = commands.add_parser("import-cohort")
    cohort.add_argument("path")
    cohort.add_argument("--name", required=True)
    marks = commands.add_parser("import-marks")
    marks.add_argument("path")
    pg_atlas = commands.add_parser(
        "import-playgroup-atlas",
        help="import Playgroup.gg Card Atlas records (HTML, JSON, JSONL, or TSV/CSV)",
    )
    pg_atlas.add_argument("path", help="path to HTML, JSON, JSONL, or TSV/CSV Playgroup file")
    pg_atlas.add_argument("--source-title", help="optional custom source title")
    pg_atlas.add_argument("--snapshot-date", help="optional snapshot date (YYYY-MM-DD)")
    edhrec_manifest = commands.add_parser("import-edhrec-manifest")
    edhrec_manifest.add_argument("path")
    edhrec_manifest.add_argument("--raw-folder")
    fetch_roles = commands.add_parser("fetch-roles")
    fetch_roles.add_argument("--identity", required=True, help="color identity, for example WUG")
    fetch_roles.add_argument("--out", required=True, help="role file to write, then imported")
    replace_help = "let a full snapshot remove claims that the new snapshot no longer lists"
    fetch_roles.add_argument("--replace-scope", action="store_true", help=replace_help)
    import_roles = commands.add_parser("import-roles")
    import_roles.add_argument("path")
    import_roles.add_argument("--replace-scope", action="store_true", help=replace_help)
    import_rulings = commands.add_parser(
        "import-rulings",
        help="official card rulings (Scryfall rulings JSONL, one ruling per line); the "
        "rulings of each named file replace the ones stored from a file of that name",
    )
    import_rulings.add_argument("paths", nargs="+")
    owner_marks = commands.add_parser(
        "import-owner-marks",
        help="merge favorites, exclusions and notes from a marks file (never a rating)",
    )
    owner_marks.add_argument("path")
    owner_marks.add_argument(
        "--rows",
        action="store_true",
        help="also print one line per entry: IMPORTED, NOT_FOUND, CONFLICT or IGNORED",
    )
    labels = commands.add_parser(
        "check-role-labels", help="compare the role query slugs with a list of tagger labels"
    )
    labels.add_argument("path", help="JSON list or one label per line")
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8765, help="default: 8765")
    serve.add_argument("--open", action="store_true", help="open the browser")
    commands.add_parser("status")
    doctor_cmd = commands.add_parser(
        "doctor",
        help="check local BUILD prerequisites (Python 3.12+, SQLite store, static card facts, repo BUILD data)",
    )
    doctor_cmd.add_argument("--json", action="store_true", help="print diagnostics as JSON")
    backup_cmd = commands.add_parser(
        "backup",
        help="create a timestamped, consistent local backup of the Studio store",
    )
    backup_cmd.add_argument(
        "--to",
        required=True,
        type=Path,
        dest="to",
        help="destination folder outside the repository and outside the Studio data folder",
    )
    backup_cmd.add_argument("--json", action="store_true", help="print backup manifest as JSON")
    restore_cmd = commands.add_parser(
        "restore",
        help="check a backup folder and restore it into an empty data folder",
    )
    restore_cmd.add_argument(
        "--from",
        required=True,
        type=Path,
        dest="source",
        help="backup folder (the one with backup_manifest.json)",
    )
    restore_cmd.add_argument(
        "--to",
        required=True,
        type=Path,
        dest="to",
        help="new or empty folder outside the repository; existing data is never overwritten",
    )
    restore_cmd.add_argument("--json", action="store_true", help="print the report as JSON")
    migrate_cmd = commands.add_parser(
        "migrate",
        help="show what the next open does to the store (Schema 22a, #1703): --dry-run migrates "
        "a copy and reports; a real migration happens on the next open, after a backup",
    )
    migrate_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help="migrate a temporary copy and report; the real store is never written",
    )
    migrate_cmd.add_argument("--json", action="store_true", help="print the report as JSON")
    export_state_cmd = commands.add_parser(
        "export-state",
        help="write the user state (decks, revisions, marks, profiles, TAM prices, play notes) as studio-user-state-3",
    )
    export_state_cmd.add_argument(
        "--to",
        help="file or folder (inside the repository only without sensitive text); default: <data>/state-exports/",
    )
    export_state_cmd.add_argument(
        "--check", action="store_true", help="only report what would block the export"
    )
    export_state_cmd.add_argument("--json", action="store_true", help="print the header as JSON")
    import_state_cmd = commands.add_parser(
        "import-state", help="read a studio-user-state-1/2/3 file into a fresh data folder"
    )
    import_state_cmd.add_argument("file")
    import_state_cmd.add_argument(
        "--verify", action="store_true", help="check the SHA-256 and list rows per table only"
    )
    import_state_cmd.add_argument("--json", action="store_true", help="print the report as JSON")
    commands.add_parser(
        "data-report", help="counts-only report on what the store has, lacks and does not know"
    )
    sources_cmd = commands.add_parser(
        "sources", help="print or write the evidence sources inventory (P0)"
    )
    sources_cmd.add_argument("--out", help="optional output path to write source_inventory.json")
    sources_cmd.add_argument(
        "--verified-only",
        action="store_true",
        help="filter the evidence sources output to only VERIFIED sources",
    )
    for name in _SOURCE_DATA_COMMANDS:
        commands.choices[name].add_argument(
            "--commander", default=LEGACY_COMMANDER, help=commander_help
        )
    return parser


def _warm_caches(data: str | None) -> None:
    """Fill the caches of the commander-level figures for the commanders that have source data,
    in the background, so the first page load of the Owner does not pay for the corpus counts.
    Runs only under ``serve`` (never in tests), each step on its own so one failure keeps the
    others, and every error is swallowed: a warm-up must never stop the server. A request that
    needs a figure still being computed here waits for it (``cache.cached``), it does not
    compute it a second time."""
    from . import builder, land_advisor, strength_view, universe
    from .web import StrengthBody, layer_overview_cached, strength_answer

    try:
        store = StudioStore.open(data)
    except Exception:  # a warm-up must never stop the server
        return
    try:
        if store.path is None:  # an in-memory store has nothing a request could share
            return
        for item in builder.list_commanders(store):
            if not (item.get("has_data") and item.get("in_collection")):
                continue
            name = str(item["name"])

            def pool(name: str = name) -> None:
                builder.pool_cards(store, [name])
                settings = strength_view.resolve_settings(
                    store, preset=None, profile=None, settings=None
                )
                strength_view.compute(store, name, settings)
                universe.options(store, commander_names=[name])

            def strength(name: str = name) -> None:
                # the route's own entry (default settings), so the page's request finds it
                strength_answer(store, StrengthBody(commander=name))

            steps = (
                ("pool", pool),
                ("strength", strength),
                ("layers", lambda name=name: layer_overview_cached(store, name)),
                ("cohort_shapes", lambda name=name: builder.cohort_shapes(store, [name])),
                ("land_groups", lambda name=name: land_advisor.source_deck_groups(store, [name])),
                ("combo_partners", lambda name=name: builder._cached_combo_partners([name])),
            )
            for label, step in steps:
                try:
                    step()
                except Exception as error:  # best effort: one line, no traceback
                    print(f"warm-up {label}: {type(error).__name__}", file=sys.stderr)
    except Exception:  # best effort only
        pass
    finally:
        store.close()


def _serve(
    data: str | None, port: int = 8765, open_browser: bool = False, *, host: str = "127.0.0.1"
) -> int:
    import threading
    import webbrowser

    import uvicorn

    from .instance_lock import InstanceAlreadyRunning, InstanceLock, resolve_data_folder
    from .state_export import start_copy_best_effort
    from .web import create_app

    lock = InstanceLock(resolve_data_folder(data))
    try:
        lock.acquire()
    except InstanceAlreadyRunning as error:
        print(f"error: {error}", file=sys.stderr)
        return 3
    try:
        store = StudioStore.open(data)
        store.close()
        start_copy_best_effort(data)
        threading.Thread(target=_warm_caches, args=(data,), daemon=True).start()
        address = f"http://{host}:{port}/"
        print(f"Owner Build Studio: {address}  (stop with Ctrl+C)")
        if open_browser:
            threading.Timer(1.0, webbrowser.open, args=(address,)).start()
        uvicorn.run(create_app(data), host=host, port=port, log_level="warning")
        return 0
    finally:
        lock.release()


def _read_labels(path: str) -> list[str]:
    text = Path(path).read_text(encoding="utf-8")
    if text.lstrip().startswith("["):
        loaded = json.loads(text)
        if not isinstance(loaded, list) or not all(isinstance(item, str) for item in loaded):
            raise SystemExit(f"{path}: expected a JSON list of strings")
        return [str(item) for item in loaded]
    return text.splitlines()


def _run(args: argparse.Namespace, store: StudioStore) -> object:
    """Run one store command and return its printable result."""
    result: object
    if args.command == "bind-commander":
        added = store.bind_unbound(args.commander, basis="OWNER_DECLARED")
        result = {"commander": args.commander, "commander_bindings_added": added}
    elif args.command == "commanders":
        result = list_commanders(store)
    elif args.command == "import-inventory":
        result = importers.import_inventory_workbook(store, args.path)
    elif args.command == "import-printings":
        imported = importers.import_inventory_workbook(store, args.path)
        result = {**imported, **printings.resolve_printing_images(store, bulk_path=args.bulk)}
    elif args.command == "import-corpus-register":
        result = importers.import_corpus_register(store, args.path)
    elif args.command == "import-corpus-cards":
        result = importers.import_corpus_card_parts(
            store, args.paths, allow_deck_move=args.allow_deck_move
        )
    elif args.command == "import-edhrec":
        result = importers.import_edhrec_table(store, args.path)
    elif args.command == "import-edhrec-manifest":
        result = importers.import_edhrec_capture_manifest(
            store, args.path, raw_folder=args.raw_folder
        )
    elif args.command == "import-marks":
        result = importers.import_card_marks(store, args.path)
    elif args.command == "import-playgroup-atlas":
        result = importers.import_playgroup_atlas(
            store, args.path, source_title=args.source_title, snapshot_date=args.snapshot_date
        )
    elif args.command == "import-edhrec-cardrecs":
        result = importers.import_edhrec_cardrecs_csv(store, args.path)
    elif args.command == "import-edhrec-delta":
        result = importers.import_edhrec_delta_jsonl(store, args.path)
    elif args.command == "import-hub":
        result = importers.import_hub_corpus(store, args.path)
    elif args.command == "import-signals":
        try:
            result = signals.import_signals(
                store, args.folder, commander=args.commander, replace=not args.append
            )
        except ValueError as error:
            raise SystemExit(f"import-signals: {error}") from None
    elif args.command == "import-tam-prices":
        try:
            result = tam_prices.import_scryfall_prices(store, args.path, bulk_date=args.bulk_date)
        except (OSError, EOFError, zlib.error, ValueError) as error:
            raise SystemExit(f"import-tam-prices: {error}") from None
    elif args.command == "import-cardmarket-priceguide":
        if args.products and not args.file:
            raise SystemExit(
                "import-cardmarket-priceguide: --products gilt nur zusammen mit --file "
                "(ohne --file lädt der Befehl Preisführer und Produktliste selbst)"
            )
        try:
            if args.file:
                guide, products = args.file, args.products
            else:
                if store.path is None:
                    raise SystemExit("import-cardmarket-priceguide: no data folder")
                folder = store.path.parent / "cardmarket"
                fetched = tam_cardmarket.download(folder)
                guide = str(folder / tam_cardmarket.PRICE_GUIDE_FILE)
                products = str(folder / tam_cardmarket.PRODUCT_LIST_FILE)
            result = tam_prices.import_cardmarket_priceguide(
                store, guide, products_path=products, guide_date=args.date
            )
            if not args.file:
                result["files"] = fetched
        except (tam_cardmarket.DownloadFailed, OSError, EOFError, zlib.error, ValueError) as error:
            raise SystemExit(f"import-cardmarket-priceguide: {error}") from None
    elif args.command == "import-tam-cardmarket-csv":
        try:
            result = tam_prices.import_cardmarket_csv(
                store, args.deck_id, args.path, branch=args.branch, filters=args.filters
            )
        except (OSError, KeyError, ValueError) as error:
            raise SystemExit(f"import-tam-cardmarket-csv: {error}") from None
    elif args.command == "import-scryfall":
        if args.append_missing:
            try:
                result = catalog.import_scryfall_oracle(store, args.path, append_missing=True)
            except (OSError, EOFError, zlib.error, ValueError) as error:
                raise SystemExit(f"import-scryfall: {error}") from None
        else:
            result = catalog.import_scryfall_oracle(
                store, args.path, disambiguation_path=args.disambiguation
            )
    elif args.command == "import-lab-deck":
        result = importers.import_lab_deck_snapshot(
            store,
            args.path,
            deck_id=args.deck_id,
            name=args.name,
            branch=args.branch,
        )
    elif args.command == "import-cohort":
        result = catalog.import_cohort(store, args.path, cohort=args.name)
    elif args.command == "fetch-roles":
        result = roles.import_roles(
            store,
            roles.fetch_role_file(args.identity, args.out),
            allow_scope_replace=args.replace_scope,
        )
    elif args.command == "import-roles":
        result = roles.import_roles(store, args.path, allow_scope_replace=args.replace_scope)
    elif args.command == "import-rulings":
        try:
            result = rulings.import_rulings(store, args.paths)
        except (ValueError, OSError) as error:
            raise SystemExit(f"import-rulings: {error}") from None
    elif args.command == "import-owner-marks":
        result = import_owner_marks(store, args.path, detail=args.rows)
    elif args.command == "import-selection":
        result = importers.import_studio_selection(
            store, args.path, deck_id=args.deck_id, name=args.name,
            commander_names=args.commander,
        )  # fmt: skip
    elif args.command == "pool":
        pool = legal_pool(store, args.commander)
        result = {
            "legal": len(pool),
            "available": sum(1 for row in pool if row["available"] > 0),
        }
    elif args.command == "check":
        issues = validate_revision(store, args.revision_id, owned_only=not args.allow_unowned)
        result = {
            "revision_id": args.revision_id,
            "errors": sum(1 for issue in issues if issue.severity == "error"),
            "by_code": dict(Counter(issue.code for issue in issues)),
            "issues": [issue.message for issue in issues],
        }
    elif args.command == "export":
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(lab_snapshot(store, args.revision_id), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        result = {"written": args.out}
    elif args.command == "data-report":
        result = data_report(store)
    elif args.command == "inclusion":
        result = corpus_inclusion(store, args.card_name, [args.commander], play_group=args.group)
    elif args.command == "import-decklists":
        result = decklist_import.import_decklists(
            store, args.path, format=args.format, commander=args.commander
        )
    elif args.command == "import-tagger-roles":
        result = research_import.import_tagger_roles(store, args.path, force=args.force)
    elif args.command == "relink-corpus":
        result = catalog.relink_corpus(store)
    elif args.command == "profiles":
        result = {"profiles": universe.list_profiles(store)}
    elif args.command == "save-profile":
        spec = {
            "platforms": args.platforms or [],
            "cohorts": args.cohorts or [],
            "commanders": args.commanders or [],
            "date_from": args.date_from,
            "date_to": args.date_to,
            "min_main_cards": args.min_main_cards,
            "min_universe": args.min_universe,
            "must_contain": args.must_contain or [],
        }
        result = universe.save_profile(store, args.name, spec)
    elif args.command == "delete-profile":
        try:
            universe.delete_profile(store, args.name)
        except KeyError:
            raise SystemExit(f"delete-profile: unknown universe profile: {args.name}") from None
        result = {"deleted": args.name}
    elif args.command == "universe-inclusion":
        result = universe.inclusion(
            store,
            profile=args.profile,
            card_names=args.cards,
            commander_names=[args.commander],
        )
    else:
        result = {
            table: store.count(table)
            for table in (
                "source",
                "card",
                "inventory",
                "deck",
                "deck_revision",
                "corpus_deck",
                "corpus_deck_card",
                "observation",
                "scryfall_card",
                "corpus_cohort",
                "neutral_board_row",
                "simulation_run",
                "universe_profile",
            )
        }
    return result


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "serve":
        return _serve(args.data, args.port, args.open, host=args.host)
    if args.command == "doctor":
        from .doctor import main_doctor

        return main_doctor(args.data, as_json=bool(args.json))
    if args.command == "backup":
        from .backup import create_backup
        from .store import studio_data_dir

        folder = Path(args.data).resolve() if args.data else studio_data_dir()
        try:
            manifest = create_backup(folder, args.to)
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        except (OSError, RuntimeError, sqlite3.Error) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
        else:
            print(str(manifest["backup_dir"]))
        return 0
    if args.command == "restore":
        from .backup import restore_backup

        try:
            restored = restore_backup(args.source, args.to)
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        except (OSError, RuntimeError, sqlite3.Error) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(restored, indent=2, ensure_ascii=False))
        else:
            print(str(restored["restored_to"]))
        return 0
    if args.command == "migrate":
        from .migrate import REAL_MIGRATION_NOTE, dry_run, format_report
        from .store import studio_data_dir

        if not args.dry_run:
            print(REAL_MIGRATION_NOTE)
            return 0
        folder = Path(args.data).resolve() if args.data else studio_data_dir()
        try:
            migration = dry_run(folder)
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        except (OSError, sqlite3.Error) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(migration, indent=2, ensure_ascii=False))
        else:
            print(format_report(migration))
        return 0
    if args.command == "export-state":
        from .state_export import run_export_command

        return run_export_command(args)
    if args.command == "import-state":
        from .state_export import run_import_command

        return run_import_command(args)
    if args.command == "import-all":
        from .import_all import run_command

        return run_command(args)
    if args.command == "ranking-check":
        from .ranking_check import run_command as run_ranking_check_command

        return run_ranking_check_command(args)
    if args.command == "check-role-labels":
        print(json.dumps(roles.check_role_labels(_read_labels(args.path)), indent=2))
        return 0
    if args.command == "sources":
        from .sources import (
            SourceStatus,
            source_inventory_payload,
            write_source_inventory_json,
        )

        status_filter: SourceStatus | None = (
            "VERIFIED" if getattr(args, "verified_only", False) else None
        )

        if getattr(args, "out", None):
            written = write_source_inventory_json(args.out, status=status_filter)
            print(json.dumps({"written": str(written)}, indent=2))
        else:
            print(
                json.dumps(
                    source_inventory_payload(status=status_filter),
                    indent=2,
                    ensure_ascii=False,
                )
            )
        return 0
    store = StudioStore.open(args.data)
    try:
        result: object
        if args.command in _SOURCE_DATA_COMMANDS:
            # Source data is always bound to one commander: every row this import writes
            # is bound to it, and a key that belongs to another commander is refused.
            if args.command == "import-hub" and store.other_commanders(args.commander):
                # The hub import replaces the whole deck corpus and all neutral rows.
                raise SystemExit(
                    "import-hub: refused. The hub import replaces all source decks and "
                    "neutral rows, and this store holds source data of another commander "
                    f"than {args.commander!r}."
                )
            before = store.count("commander_binding")
            try:
                with store.importing_for(args.commander):
                    result = _run(args, store)
            except sqlite3.IntegrityError as error:
                if BOUND_ELSEWHERE not in str(error):
                    raise
                kept = (
                    f"Nothing of that file was written; files of the folder imported before "
                    f"it stay imported for {args.commander!r}."
                    if args.command in _PER_FILE_COMMANDS
                    else "Nothing was imported."
                )
                raise SystemExit(
                    f"{args.command}: stopped. The import writes a deck, cohort, run or "
                    f"neutral source that is bound to another commander than "
                    f"{args.commander!r}. {kept}"
                ) from None
            except ValueError as error:
                raise SystemExit(f"{args.command}: {error}") from None
            if isinstance(result, dict):
                added = store.count("commander_binding") - before
                result = {
                    **result,
                    "commander": args.commander,
                    "commander_bindings_added": added,
                }
        else:
            result = _run(args, store)
            if args.command == "import-corpus-cards" and isinstance(result, dict):
                # Card rows can show that a deck belongs to another commander than the
                # one its register import declared; such a deck is counted for nobody.
                released = store.release_contradicted_bindings()
                result = {**result, "commander_bindings_released": released}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
