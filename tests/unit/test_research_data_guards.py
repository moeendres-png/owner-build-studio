"""Guards for the committed research data: no prices, no dumps, no model or vendor names."""

from __future__ import annotations

import csv
import re
from pathlib import Path

MAX_RESEARCH_FILE_BYTES = 3 * 1024 * 1024  # 3 MiB ceiling (blocks 4 MB+ dumps under data/research/)
_BYTECODE_SUFFIXES = frozenset({".pyc", ".pyo"})
_MODEL_VENDOR_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"claude|sonnet|haiku|anthropic|"
    r"opus[\s_-]?(?:[0-9][0-9a-z.]*|rater|review|stufe|modell|model)|"
    r"(?:rater|model|modell|stufe|tier|review)[^\n]{0,24}(?<![A-Za-z0-9])opus|"
    r"openai|gpt[\s_-]?[0-9][0-9a-z.]*|chatgpt|"
    r"o[134](?:-(?:mini|pro|preview))?|"
    r"gemini|deepseek|llama[\s_-]?[0-9][0-9a-z.]*|mistral|qwen|grok|copilot|codex"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _is_bytecode_cache(path: Path) -> bool:
    return "__pycache__" in path.parts or path.suffix in _BYTECODE_SUFFIXES


def _iter_committed_files(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.rglob("*"))
        if not _is_bytecode_cache(path) and (path.is_file() or path.is_symlink())
    ]


def _oversized_research_files(
    root: Path, limit_bytes: int = MAX_RESEARCH_FILE_BYTES
) -> list[tuple[str, int]]:
    hits: list[tuple[str, int]] = []
    for path in _iter_committed_files(root):
        if path.is_symlink():
            hits.append((path.relative_to(root).as_posix(), -1))
            continue
        size = path.stat().st_size
        if size > limit_bytes:
            hits.append((path.relative_to(root).as_posix(), size))
    return hits


def _find_model_vendor_mentions(paths: list[Path]) -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for path in sorted(paths):
        if _is_bytecode_cache(path):
            continue
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in _MODEL_VENDOR_RE.finditer(line):
                hits.append((path.as_posix(), line_no, match.group(0)))
    return hits


def test_card_global_signals_csv_has_no_price_columns() -> None:
    csv_path = Path("data/research/deckbuilder_1655/card_global_signals.csv")
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    assert fieldnames == [
        "card_name",
        "card_slug",
        "fetch_status",
        "num_decks",
        "potential_decks",
        "inclusion_share",
        "salt",
        "rarity",
        "source_file",
    ]
    assert all("price" not in col.lower() for col in fieldnames)
    assert len(rows) == 1655


def test_committed_research_data_files_stay_within_size_limit() -> None:
    """#1745 (#1768 P3-2): no single file under ``data/research/`` may exceed 3 MiB."""
    root = Path("data/research")
    files = _iter_committed_files(root)
    assert len(files) >= 10
    assert _oversized_research_files(root) == []


def test_oversized_research_file_is_caught_by_size_guard(tmp_path: Path) -> None:
    """Negative control: a 4 MiB file under ``data/research/`` is flagged; ``__pycache__`` ignored."""
    root = tmp_path / "data" / "research"
    pycache = root / "__pycache__"
    pycache.mkdir(parents=True)
    (root / "ok.json").write_bytes(b"{}\n")
    big_size = 4 * 1024 * 1024
    (pycache / "mod.cpython-312.pyc").write_bytes(b"\xcb\x0d\x0d\x0a" + b"\xff" * big_size)
    (root / "too_large.bin").write_bytes(b"x" * big_size)
    assert _oversized_research_files(root) == [("too_large.bin", big_size)]


def test_rating_v3_plan_and_scripts_contain_no_model_or_vendor_names() -> None:
    """#1745 (#1768 P3-2, AGENTS.md §12): rating-v3 plan, reports and scripts stay neutral."""
    v3_docs = sorted(Path("docs/analysis-reports").glob("rating_v3_*.md"))
    v3_data_dirs = sorted(
        path for path in Path("data/research").glob("chulane_rubric_v3_*") if path.is_dir()
    )
    v3_data_files = [
        path for directory in v3_data_dirs for path in _iter_committed_files(directory)
    ]
    assert len(v3_docs) >= 1
    assert len(v3_data_files) >= 1
    assert _find_model_vendor_mentions([*v3_docs, *v3_data_files]) == []


def test_rating_v4_plan_scripts_and_data_contain_no_model_or_vendor_names() -> None:
    """#2108 (AGENTS.md §12): rating-v4 plan, reports, scripts and data stay neutral."""
    v4_docs = sorted(Path("docs/analysis-reports").glob("rating_v4_*.md"))
    v4_data_dirs = sorted(
        path for path in Path("data/research").glob("chulane_rubric_v4_*") if path.is_dir()
    )
    v4_data_files = [
        path for directory in v4_data_dirs for path in _iter_committed_files(directory)
    ]
    assert len(v4_docs) >= 1
    assert len(v4_data_files) >= 1
    v4_files = [*v4_docs, *v4_data_files]
    assert _find_model_vendor_mentions(v4_files) == []


def test_rating_v4_run_files_do_not_name_the_owner() -> None:
    """The public run files and the round 1 report carry no first name of the Owner."""
    root = Path("data/research/chulane_rubric_v4_20261204/pilot")
    runs = [
        p for name in ("pilot_a_run", "r1/pilot_a_run") for p in _iter_committed_files(root / name)
    ]
    assert len(runs) >= 86
    report = Path("docs/analysis-reports/rating_v4_round1_bericht_20261205.md")
    hits = [p.name for p in [*runs, report] if "moritz" in p.read_text(encoding="utf-8").lower()]
    assert hits == []


def test_model_vendor_guard_catches_leaks_and_ignores_bytecode_and_mtg_opus(tmp_path: Path) -> None:
    """Negative control: model/rater/snake_case leaks are caught; bytecode and MTG Opus pass."""
    sample = tmp_path / "plan.md"
    sample.write_text(
        "Rater A = Opus\n"
        "Rater B = GPT 4 / o4-mini\n"
        "claude_sonnet = 'bad'\n"
        "Version: Opus 4.5 and GPT-4o\n"
        "Ability word: Opus — whenever you cast an instant or sorcery spell.\n",
        encoding="utf-8",
    )
    pycache = tmp_path / "__pycache__"
    pycache.mkdir()
    pyc = pycache / "extract_facts_v2.cpython-312.pyc"
    pyc.write_bytes(b"\xcb\x0d\x0d\x0a\x00\x00\x00\x00\xff\xfe")

    hits = _find_model_vendor_mentions([sample, pyc])
    assert [(line_no, token.lower()) for _path, line_no, token in hits] == [
        (1, "rater a = opus"),
        (2, "gpt 4"),
        (2, "o4-mini"),
        (3, "claude"),
        (3, "sonnet"),
        (4, "opus 4.5"),
        (4, "gpt-4o"),
    ]
