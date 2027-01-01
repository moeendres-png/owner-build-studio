"""Static guards for the Studio pages: no literal 'null' children, no price wording, labelled inputs."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "src" / "owner_build_studio" / "static"
# Price and buy wording is forbidden (AGENTS.md §12) except for two tightly scoped TAM blocks:
# the purchase list (#1637) and the single opened Finder/shortlist detail (Owner 2026-12-10, #2241).
PRICE_WORDS = re.compile(r"\b(preis\w*|kaufen|price\w*|buy)\b|€", re.IGNORECASE)
PRICE_FILE = "wishlist.js"
PRICE_BEGIN = "// TAM-RICHTWERT-BEGIN"
PRICE_END = "// TAM-RICHTWERT-END"
SELECTED_FILE = "tam_shortlist.js"
SELECTED_BEGIN = "// TAM-SELECTED-GUIDE-BEGIN"
SELECTED_END = "// TAM-SELECTED-GUIDE-END"
TAM_PRICE_ROUTE = "/api/tam/zukauf-richtwerte"
TAM_ENTRY_ROUTE = "/api/tam/cardmarket-eintrag"
# Cardmarket wording is allowed in the two TAM display blocks and in app.js inside openTamPurchase
# (the legacy entry route and filter setting). Both TAM request guards are asserted separately.
CARDMARKET_WORD = re.compile(r"cardmarket", re.IGNORECASE)


def _outside_price_block(text: str, begin: str = PRICE_BEGIN, finish: str = PRICE_END) -> str:
    """Remove only one correctly ordered marked block; malformed markers cannot weaken a guard."""
    if text.count(begin) != 1 or text.count(finish) != 1:
        return text
    start, end = text.index(begin), text.index(finish)
    return text if end < start else text[:start] + text[end + len(finish) :]


# Owner decision 2026-11-19 (E14, #1187, #1636): the word "Zukauf" (missing-card wishlist
# without prices) is allowed in BUILD only: its wishlist helpers and the BUILD page (#1648),
# including the "Zukauf" filter of its Recommendations tab (#2630).
ZUKAUF_WORDS = re.compile(r"\bzuk[aä]u[fe]\w*", re.IGNORECASE)
ZUKAUF_FILES = frozenset({"wishlist.js", "app.js", "index.html", "recommend.js"})


def _files(pattern: str) -> list[Path]:
    found = sorted(STATIC.glob(pattern))
    assert found, pattern
    return found


def _replace_children_calls(source: str) -> list[tuple[int, str, str]]:
    """(line, arguments, top-level text) of every .replaceChildren( call; the top-level text
    holds only what sits directly in the argument list, not inside nested calls or strings."""
    found: list[tuple[int, str, str]] = []
    for match in re.finditer(r"\.replaceChildren\(", source):
        start = match.end()
        depth, pos, quote, top = 1, start, "", []
        while pos < len(source):
            char = source[pos]
            if quote:
                if char == "\\":
                    pos += 2
                    continue
                if char == quote:
                    quote = ""
            elif char in "\"'`":
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1:
                top.append(char)
            pos += 1
        found.append((source.count("\n", 0, match.start()) + 1, source[start:pos], "".join(top)))
    return found


def test_replace_children_never_receives_a_bare_null() -> None:
    # replaceChildren turns a null argument into the text "null"; a call whose own argument
    # list can contain null must spread through the kids() filter.
    offenders: list[str] = []
    checked = 0
    for path in _files("*.js"):
        for line, arguments, top in _replace_children_calls(path.read_text(encoding="utf-8")):
            checked += 1
            if not arguments.lstrip().startswith("...") and re.search(r"\bnull\b", top):
                offenders.append(f"{path.name}:{line}")
    assert checked > 50
    assert offenders == []


def test_no_price_wording_in_pages_and_scripts() -> None:
    for path in [*_files("*.html"), *_files("*.js")]:
        text = path.read_text(encoding="utf-8")
        if path.name == PRICE_FILE:
            text = _outside_price_block(text)
        if path.name == SELECTED_FILE:
            text = _outside_price_block(text, SELECTED_BEGIN, SELECTED_END)
        hits = PRICE_WORDS.findall(text)
        assert not hits, f"{path.name}: {hits}"


def test_price_wording_is_opened_only_for_the_one_tam_block() -> None:
    """Keep the original #1637 block and purchase-list request gate strictly confined."""
    wishlist = (STATIC / PRICE_FILE).read_text(encoding="utf-8")
    assert wishlist.count(PRICE_BEGIN) == 1 and wishlist.count(PRICE_END) == 1
    block = wishlist[wishlist.index(PRICE_BEGIN) : wishlist.index(PRICE_END)]
    assert PRICE_WORDS.search(block)  # the pattern still finds the opened wording
    assert 'const TAM_COMMANDER = "Tam, the Possibility";' in block
    assert "return commander === TAM_COMMANDER && includeUnowned === true;" in block
    # the copied wishlist text stays a plain card list
    plain = wishlist[wishlist.index("function formatWishlistText") : wishlist.index(PRICE_BEGIN)]
    assert not re.search(r"cents|eur|richtwert", plain, re.IGNORECASE)
    for path in [*_files("*.html"), *_files("*.js"), *_files("*.css")]:
        text = path.read_text(encoding="utf-8")
        if path.name != PRICE_FILE:
            assert PRICE_BEGIN not in text and PRICE_END not in text, path.name
            candidate = (
                _outside_price_block(text, SELECTED_BEGIN, SELECTED_END)
                if path.name == SELECTED_FILE
                else text
            )
            assert "eur_cents" not in candidate, path.name
            assert "tamPurchaseView" not in text or path.name == "app.js", path.name
        if path.name != "app.js":
            assert TAM_PRICE_ROUTE not in text, path.name
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert app.count(TAM_PRICE_ROUTE) == 1 and app.count("tamPurchaseView") == 1
    assert app.count(TAM_ENTRY_ROUTE) == 1
    opener = app[app.index("async function openTamPurchase(") :]
    opener = opener[: opener.index("\n}\n")]
    assert TAM_PRICE_ROUTE in opener and "tamPurchaseView" in opener and TAM_ENTRY_ROUTE in opener
    # the working list reaches the server before the first question (the server reads the draft)
    assert "if (state.dirty && state.needsDraftPut) {\n      await syncDraft();" in opener
    assert "if (!stillOpen() || !draftReady()) return;" in opener
    assert opener.index("await syncDraft();") < opener.index("answer = await ask();")
    # Cardmarket only in the TAM block and the opener; no file requests a Cardmarket address
    outside_opener = app.replace(opener, "")
    assert not CARDMARKET_WORD.search(outside_opener)
    for path in [*_files("*.html"), *_files("*.js"), *_files("*.css")]:
        text = path.read_text(encoding="utf-8")
        if path.name == PRICE_FILE:
            assert CARDMARKET_WORD.search(text[text.index(PRICE_BEGIN) : text.index(PRICE_END)])
            text = _outside_price_block(text)
        if path.name == SELECTED_FILE:
            text = _outside_price_block(text, SELECTED_BEGIN, SELECTED_END)
        if path.name != "app.js":
            assert not CARDMARKET_WORD.search(text), path.name
            assert TAM_ENTRY_ROUTE not in text, path.name
        for call in re.findall(r"(?:fetch|request|api)\(([^)]*)\)", text):
            assert "cardmarket.com" not in call, (path.name, call)
    assert "const { deckId, branch, baseRevision, changeSeq, tab } = state;" in opener
    assert opener.count("deck_id: deckId, branch, commander: COMMANDER") == 2
    assert "state.deckId === deckId && state.branch === branch" in opener
    gate = "!StudioWishlist.tamPricesAllowed(COMMANDER, state.includeUnowned)) return;"
    assert gate in opener and opener.index(gate) < opener.index(TAM_PRICE_ROUTE)
    assert app.count("openTamPurchase(") == 1
    assert app.count('id: "tam-zukauf-open", onclick: openTamPurchase') == 1
    assert "StudioWishlist.summarizeDeckOwnership(entries(), state.byId)" in opener
    button = app[app.index('id: "tam-zukauf-open"') - 200 : app.index('id: "tam-zukauf-open"')]
    assert "StudioWishlist.tamPricesAllowed(COMMANDER, state.includeUnowned)" in button


def test_selected_guide_is_confined_to_one_explicit_shortlist_card_detail() -> None:
    shortlist = (STATIC / SELECTED_FILE).read_text(encoding="utf-8")
    assert shortlist.count(SELECTED_BEGIN) == shortlist.count(SELECTED_END) == 1
    assert shortlist.index(SELECTED_BEGIN) < shortlist.index(SELECTED_END)
    block = shortlist[shortlist.index(SELECTED_BEGIN) : shortlist.index(SELECTED_END)]
    assert "cardmarket_guide" in block and "eur_cents" in block
    assert not re.search(r"api\(|fetch\(|request\(|https?://|innerHTML", block)
    assert shortlist.count("selectedGuide(") == 3  # renderer, purchase detail, collection detail
    pick = 'const answer = await get(current, {oracle_id: oracle, selection: "detail"});'
    paint = "answer.purchase_eligible === true ? selectedGuide(h, copy, answer.guide) : null"
    card = shortlist[shortlist.index("async function openCard(") :]
    assert shortlist.count(pick) == shortlist.count(paint) == shortlist.count("answer.guide") == 1
    assert shortlist.count('selection: "detail"') == 1
    assert card.index("if (!fresh(current)) return recheck();") < card.index(pick)
    checked = card[card.index(pick) : card.index(paint)]
    assert "if (!fresh(current)) return recheck();" in checked
    assert "answer.card.oracle_id !== oracle" in checked
    collection_paint = "selectedGuide(h, copy, answer.collection_guide)"
    collection_gate = '["exact", "approximate"].includes(answer.collection_guide?.collection_basis)'
    assert shortlist.count(collection_paint) == shortlist.count(collection_gate) == 1
    assert card.index(paint) < card.index(collection_gate) < card.index(collection_paint)
    web = (STATIC.parent / "web.py").read_text(encoding="utf-8")
    collection_call = "tam_prices.selected_collection_trend(db, identity)"
    assert web.count(collection_call) == 1
    detail = web[web.index('if selection in ("detail", "budget"):') :]
    budget = detail[
        detail.index('if selection == "budget":') : detail.index("collection_guide = (")
    ]
    assert collection_call not in budget
    collection = detail[detail.index("collection_guide = (") : detail.index('"card": marks.card')]
    assert collection_call in collection
    assert 'if local and ownership == "owned"' in collection
    assert "request.client.host in _LOCAL_PRICE_CLIENTS" in detail[: detail.index(collection_call)]
    assert 'if selection == "budget":' in detail[: detail.index(collection_call)]
    budget_gate = "if (answer.purchase_eligible === true && answer.budget_available === true)"
    budget_pick = 'const result = await get(current, {oracle_id: oracle, selection: "budget"});'
    budget_paint = "budgetResult.replaceChildren(selectedBudget(h, copy, oracle, result));"
    assert shortlist.count(budget_pick) == shortlist.count(budget_paint) == 1
    assert shortlist.count('selection: "budget"') == 1 and "selectedBudget(" in block
    assert (
        card.index(budget_gate)
        < card.index("onclick: async () => {", card.index(budget_gate))
        < card.index(budget_pick)
    )
    assert (
        "fresh(current) && !section.hidden"
        in card[card.index(budget_pick) : card.index(budget_paint)]
    )
    for path in [*_files("*.html"), *_files("*.js"), *_files("*.css")]:
        if path.name != SELECTED_FILE:
            text = path.read_text(encoding="utf-8")
            assert SELECTED_BEGIN not in text and SELECTED_END not in text, path.name
            assert 'selection: "detail"' not in text and "selectedGuide(" not in text, path.name
            assert 'selection: "budget"' not in text and "selectedBudget(" not in text, path.name


def test_zukauf_wording_only_on_the_build_page() -> None:
    # E14 frees "Zukauf" for BUILD, not for the other pages; price words stay forbidden in the
    # BUILD files too (previous test).
    offenders: dict[str, list[str]] = {}
    allowed_seen = 0
    for path in [*_files("*.html"), *_files("*.js")]:
        found = ZUKAUF_WORDS.findall(path.read_text(encoding="utf-8"))
        if path.name in ZUKAUF_FILES:
            allowed_seen += len(found)
        elif found:
            offenders[path.name] = found
    assert offenders == {}
    assert allowed_seen > 0  # the pattern still finds the BUILD texts
    assert ZUKAUF_WORDS.search("Zukäufe") and ZUKAUF_WORDS.search("Zukauf-Liste")


def test_every_text_input_and_select_has_a_name() -> None:
    tag = re.compile(r"<(input|select|textarea)\b([^>]*)>", re.IGNORECASE)
    unlabeled: list[str] = []
    for path in _files("*.html"):
        text = path.read_text(encoding="utf-8")
        for match in tag.finditer(text):
            attrs = match.group(2)
            if re.search(r'type="(checkbox|radio|hidden|button)"', attrs):
                continue
            ident = re.search(r'id="([^"]+)"', attrs)
            labelled = "aria-label" in attrs or "title=" in attrs
            if not labelled:
                before = text[: match.start()]
                labelled = before.rfind("<label") > before.rfind(
                    "</label>"
                )  # wrapped in an open <label>
            if not labelled:
                unlabeled.append(f"{path.name}:{ident.group(1) if ident else match.group(1)}")
    assert unlabeled == []


def test_decimals_go_through_the_german_number_helpers() -> None:
    """No raw .toFixed( or .toPrecision( in any Studio deckbuilder/tierliste script: the de-DE
    helpers StudioUI.num / StudioUI.pct / StudioUI.numFlex / StudioUI.numSig are the only place
    that formats decimals (comma, not point, and typographic minus)."""
    excluded: set[str] = set()
    scripts = [
        path
        for path in _files("*.js")
        if path.name not in excluded and not path.name.startswith("partie")
    ]
    assert len(scripts) >= 10
    for path in scripts:
        text = path.read_text(encoding="utf-8")
        assert ".toFixed(" not in text and ".toPrecision(" not in text, path.name
    ui = (STATIC / "ui.js").read_text(encoding="utf-8")
    assert 'toLocaleString(workspaceText("en-US", "de-DE"), opts)' in ui
    assert "num, pct" in ui and "numSig" in ui
    assert 'class: "num"' in (STATIC / "app.js").read_text(encoding="utf-8")


def test_deck_browser_reset_returns_to_the_source_only_default() -> None:
    """The reset button must restore the default origin ("Nur Quelldecks"): resetting to the mixed
    origin would count saved Studio decks into the source-deck denominator."""
    text = (STATIC / "decks.js").read_text(encoding="utf-8")
    assert 'state.origin = $("db-origin").value' in text
    reset = text.split('$("db-reset").addEventListener', 1)[1].split("});", 1)[0]
    assert '$("db-origin").value = "source"' in reset
    html = (STATIC / "decks.html").read_text(encoding="utf-8")
    select = html.split('<select id="db-origin">', 1)[1].split("</select>", 1)[0]
    first_option = select.strip().split(">", 1)[0]
    assert first_option.startswith('<option value="source" ')  # first option = the default


def test_small_window_filter_fold_and_compact_evidence_panel() -> None:
    """The second filter row folds behind a toggle with an active-filter chip, the evidence panel
    starts with the compact columns, and a stored column choice still wins."""
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    evidence = (STATIC / "deckevidence.js").read_text(encoding="utf-8")
    ui = (STATIC / "ui.js").read_text(encoding="utf-8")
    assert 'id="filter-toggle"' in index and 'id="filters-more"' in index
    assert 'id="filter-count"' in index
    assert "studio.builder.filters-open" in app and "updateFilterChip" in app
    assert "EVIDENCE_COMPACT" in evidence and "evidenceStoredColumns(allKeys, wide)" in evidence
    assert "studio-evidence-hidden-columns" in evidence
    assert "pill-short" in ui and "Engine-Stand noch nicht qualifiziert" in ui


def test_mobile_deck_browser_columns_and_tier_banner_stay_in_the_viewport() -> None:
    """Abnahme 2026-11-17 (B2, #1464): at 390 px the Deck-Browser and Deckbuilder grid columns
    must not be widened by child min-content, and all sentence-length badges in the tier list
    must wrap instead of running off-screen on one line."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert "@media (max-width:900px){main.browser>*{min-width:0}}" in css
    assert "main{grid-template-columns:minmax(0,1fr)}main>*{min-width:0}" in css
    assert (
        "#deck{border-left:1px solid var(--line);background:var(--panel);display:flex;flex-direction:column;min-height:0;min-width:0}"
        in css
    )
    tier_css = (STATIC / "tierliste.css").read_text(encoding="utf-8")
    assert ".badge-text{white-space:normal" in tier_css
    tier_js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    # Every sentence-length badge carries the wrapping class, pinned per site:
    # oracle banner, universe-empty note, subset note, below-minimum note,
    # calculation notices.
    for site in (
        'class: "badge warn badge-text", id: "oracle-banner"',
        'id: "universe-empty", class: "badge warn badge-text"',
        'class: "badge warn badge-text" }, subsetText(summary.subset_note))',
        'class: "badge warn badge-text" }, tierCopy(`below the minimum universe size',
        'class: "badge warn badge-text" }, strengthNotice(text))',
    ):
        assert site in tier_js, site


def test_no_raw_error_message_or_alert_or_missing_favicon_in_studio_pages() -> None:
    import shutil
    import subprocess

    node = shutil.which("node")
    for page_name in ("index.html", "tierliste.html", "decks.html"):
        html = (STATIC / page_name).read_text(encoding="utf-8")
        assert '<link rel="icon" href="data:,">' in html, page_name
    scripts = _files("*.js")
    assert len(scripts) >= 10
    for path in scripts:
        if node:
            res = subprocess.run(
                [node, "--check", str(path)], check=False, capture_output=True, text=True
            )
            assert res.returncode == 0, f"{path.name}: {res.stderr}"
        if path.name.startswith("partie"):
            continue
        text = path.read_text(encoding="utf-8")
        assert "alert(" not in text, path.name
        if path.name != "ui.js":
            assert "error.message" not in text and "err.message" not in text, path.name


def test_print_rules_are_scoped_to_the_build_list() -> None:
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    blocks = re.findall(r"@media print\{(.*)\}\s*$", css, re.MULTILINE)
    assert blocks
    for block in blocks:
        # Every selector in a print block must hang on the build-list class: no global hiding.
        selectors = re.findall(r"(?:^|\})([^{}]+)\{", block)
        assert selectors
        assert all("printing-buildlist" in selector for selector in selectors), selectors


def test_export_dialog_offers_exactly_the_server_text_formats() -> None:
    from owner_build_studio.decks import EXPORT_TEXT_FORMATS

    script = (STATIC / "exportformats.js").read_text(encoding="utf-8")
    offered = re.findall(r'\{ id: "([a-z]+)", label:', script)
    assert offered
    assert set(offered) == set(EXPORT_TEXT_FORMATS)
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert page.index("exportformats.js") < page.index("app.js")
    assert "exportFormatsSection(" in (STATIC / "app.js").read_text(encoding="utf-8")


def test_the_word_urteil_only_appears_in_negations() -> None:
    allowed = re.compile(r"\bkein(?:e|en|es)?\s+(?:\w+\s+)?Urteil", re.IGNORECASE)
    studio = STATIC.parent
    sources = [*_files("*.js"), *_files("*.html"), *sorted(studio.glob("*.py"))]
    assert len(sources) > 20
    offenders: list[str] = []
    for path in sources:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in re.finditer(r"Urteil", line):
                if not allowed.search(line[max(0, match.start() - 24) : match.end()]):
                    offenders.append(f"{path.name}:{number}")
    assert offenders == []


def test_no_page_calls_the_removed_prefilter_or_tournament_conversion() -> None:
    """Q1-b1 (#1676, E15 Q1): the heuristic prefilter button and the TopDeck Mit/Ohne panel
    left the Studio; no page, script or style may still call or style them."""
    sources = [*_files("*.js"), *_files("*.html"), *_files("*.css")]
    assert len(sources) > 20
    for token in (
        "/api/prefilter",
        "/api/tournament-conversion",
        "topdeck-conversion-panel",
        "conv-filter-row",
        "loadTournamentConversion",
    ):
        hits = [path.name for path in sources if token in path.read_text(encoding="utf-8")]
        assert hits == [], (token, hits)


def test_the_tier_page_knows_no_rubric_v1_simulation_or_conversion_component() -> None:
    """Q1-b4 (#1679, E15 Q1): the index lost the components ``rubric`` (rubric v1),
    ``simulation`` and ``tournament_conversion``; the tier page names none of them as a
    component any more. Rubric v2 stays as the column "Kartenverständnis (Modellurteil)"."""
    sources = [*_files("*.js"), *_files("*.html"), *_files("*.css")]
    assert len(sources) > 20
    source_by_file = {path.name: path.read_text(encoding="utf-8") for path in sources}
    # The compatibility notice may translate an obsolete setting's name without exposing
    # it as a control, component, or rating input.
    tier = source_by_file["tierliste.js"]
    start = tier.index("function strengthNotice(text)")
    end = tier.index("// Summary header", start)
    source_by_file["tierliste.js"] = tier[:start] + tier[end:]
    for token in (
        "block-subjective",
        "block-simulation",
        'c.component === "rubric"',
        'c.component === "simulation"',
        'c.key !== "simulation"',
        'c.key === "rubric"',
        "tournament_conversion",
        "Raster-Bewertung",
    ):
        hits = [name for name, source in source_by_file.items() if token in source]
        assert hits == [], (token, hits)
    # positive case: the rubric v2 column stays
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    assert "// ---------- rubric v2 judgement" in js
    assert "Card Understanding (Model Judgment)" in js


def test_no_raw_model_code_and_average_mana_value_uses_the_german_formatter() -> None:
    """Visible texts say "Modellrechnung", not the internal code, and a mana-value average goes
    through StudioUI.num (comma), not a raw number (QA finding B3/B4, #1464)."""
    scripts = [p for p in _files("*.js") if not p.name.startswith("partie")]
    assert len(scripts) >= 10
    for path in scripts:
        assert "HEURISTIC_MODEL" not in path.read_text(encoding="utf-8"), path.name
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "${shape.mana_value === null" not in app
    packages = (STATIC / "packages.js").read_text(encoding="utf-8")
    assert "StudioUI.num(m.deck" in packages and "StudioUI.num(m.target" in packages


def _node_json(script: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run(
        [node, "-"], input=script, capture_output=True, text=True, check=True, cwd=STATIC
    )
    return json.loads(done.stdout)


def test_draft_export_matches_the_server_text_for_astral_names_and_partners() -> None:
    from owner_build_studio.decks import export_text

    # U+FF5E sorts before U+1F600 by code point (Python) but after it by UTF-16 unit (JS).
    names = ["\U0001f600 Grin", "\uff5e Tilde", "Zed", "Apple", "Zed"]
    script = (
        "const E = require('./exportformats.js');"
        f"const names = {json.dumps(names)};"
        "const cmd = [{name: 'Zoe', quantity: 1}, {name: 'Abe', quantity: 1}];"
        "const main = names.map((name) => ({name, quantity: 1}));"
        "console.log(JSON.stringify(['moxfield', 'plain'].map((f) => E.exportFormatText(f, cmd, main))));"
    )
    drafts = _node_json(script)
    rows = [{"zone": "commander", "oracle_name": n, "quantity": 1} for n in ("Zoe", "Abe")]
    rows += [{"zone": "main", "oracle_name": n, "quantity": 1} for n in names]
    server = [export_text(rows, f) for f in ("moxfield", "plain")]  # type: ignore[arg-type]
    assert drafts == server
    assert "2 Zed" in server[0]
    assert server[0].index("\uff5e Tilde") < server[0].index("\U0001f600 Grin")


def test_build_list_keys_are_stable_order_free_and_per_location() -> None:
    script = """
const B = require('./buildlist.js');
const state = {baseRevision: null, dirty: true, deckId: 'd'};
const key = (entries) => B.buildListKey({state, entries: () => entries});
const a = {card_id: 'c1', zone: 'main', quantity: 1};
const b = {card_id: 'c2', zone: 'main', quantity: 2};
const box = (id) => ({location_id: id});
console.log(JSON.stringify({
  same: key([a, b]) === key([a, b]),
  order: key([a, b]) === key([b, a]),
  changed: key([a, b]) !== key([a, {...b, quantity: 3}]),
  zone: key([a, b]) !== key([a, {...b, zone: 'commander'}]),
  tick: [B.buildListTickId(box('box-1'), a), B.buildListTickId(box('box-2'), a),
         B.buildListTickId(box(null), a)],
  draft: key([a, b]).startsWith('buildlist:d:entwurf-'),
}));
"""
    result = _node_json(script)
    assert result == {
        "same": True,
        "order": True,
        "changed": True,
        "zone": True,
        "tick": ["box-1:c1", "box-2:c1", "unknown:c1"],
        "draft": True,
    }


def test_the_column_menu_host_id_is_the_same_in_html_and_js() -> None:
    """Q1-b2 (#1677): the host of the Kompakt/Detail menu was renamed from ``layer-controls``;
    the id the script looks up must be the id the page has, and the old one is gone."""
    import re

    html = (STATIC / "tierliste.html").read_text(encoding="utf-8")
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    body = js[js.index("function renderColumnControls() {") :]
    looked_up = re.search(r'const host = \$\("([^"]+)"\);', body)
    assert looked_up is not None
    assert f'id="{looked_up.group(1)}"' in html
    assert looked_up.group(1) == "col-controls"
    for name in ("tierliste.html", "tierliste.js", "tierliste.css", "app.css"):
        assert "layer-controls" not in (STATIC / name).read_text(encoding="utf-8"), name


def test_tierliste_ux_batch_1_contract() -> None:
    """UX batch 1 (#1369): one labelled scroll region with a skip link, the method panels behind one
    closed details, a dialog window, table semantics, plain English instead of raw codes, and the
    comparison "Same role" as a view mode (the quick toggle sends no recalculation)."""
    html = (STATIC / "tierliste.html").read_text(encoding="utf-8")
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    css = (STATIC / "tierliste.css").read_text(encoding="utf-8")
    assert html and js and css
    assert 'class="skip-link" href="#pool-body"' in html
    assert 'id="pool-body" role="region"' in html and 'aria-label="Usage data: card table"' in html
    assert 'role="dialog" aria-modal="true" aria-labelledby="modal-title"' in html
    method = html.split('<details id="method-panel"', 1)[1].split("</details>", 1)[0]
    panel_ids = [
        "data-state",
        "notice",
        "universe-panel",
        "strength-panel",
        "role-audit-panel",
    ]
    assert "Method and data coverage" in method
    for panel_id in panel_ids:
        assert f'id="{panel_id}"' in method, panel_id  # behind the one details, not above the table
        assert f'id="{panel_id}"' in html.split('<div id="filters">', 1)[0]
    assert 'id="tier-bar"' in html and 'id="col-controls"' in html
    # table semantics, sticky columns, one scroll area
    for token in (
        'scope: "col"',
        '"aria-sort"',
        'class: "visually-hidden"',
        '"aria-pressed": String(state.tab',
        "th-sort",
    ):
        assert token in js, token
    assert "position:sticky;left:0" in css and "#pool-body .table-wrap{overflow:visible}" in css
    assert "body.modal-open" in css and "closeModal" in js and "trapModalFocus" in js
    # Labels explain raw codes in English; the machine code remains available in the title.
    for code, english, german in (
        ("COMPLETE", "Complete", "vollständig"),
        ("NORMALIZED_SOURCE", "Normalized source", "Quelle, vereinheitlicht"),
        ("DERIVED_DESCRIPTIVE", "Derived, descriptive", "abgeleitet, beschreibend"),
        (
            "NEGATIVE_NEUTRAL",
            "Negative value treated as neutral",
            "negativer Wert, neutral gewertet",
        ),
    ):
        assert f'{code}: tierCopy("{english}", "{german}")' in js, code
    for raw_label in ("(ZERO_COUNT)", "(NOT_LISTED)", "(NOT_COLLECTED)", "EDHREC Inclusion"):
        assert raw_label not in js, raw_label
    assert "keine echte oracle_id" not in js and "lack Oracle IDs" in js
    assert "typeLabel(group)" in js and 'Artifact: tierCopy("Artifact", "Artefakt")' in js
    # no tier/role-rank comparison toggle remains, and legacy rank fields are never read
    assert "rank_group: group" not in js and "data-rank-group" not in html
    assert "role_ranks" not in js and "Role rank" not in js
    for forbidden in ("innerHTML", "style=", 'setAttribute("style"', ".toFixed("):
        assert forbidden not in js and forbidden not in html, forbidden


def test_usage_box_has_no_index_split_left() -> None:
    """The usage box shows counted n/N only: no index split into points/percentages."""
    source = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    for token in ("indexShares", "percentOrUnder", "Contribution to the index"):
        assert token not in source, token
    assert "function usageBox(card" in source and "usageCounts(item)" in source


def _ui_helpers_prelude() -> str:
    """The real locale-aware number helpers in a small StudioUI for Node tests."""
    ui = (STATIC / "ui.js").read_text(encoding="utf-8")
    localization = ui[ui.index("const pageIsEnglish") : ui.index("// ---------- toasts")]
    ui_part = ui[
        ui.index("function _formatNumber(n, opts) {") : ui.index("// Table readiness codes")
    ]
    return (
        "const StudioUI = (() => {"
        + localization
        + ui_part
        + "return {num, pct, numFlex, numSig, workspaceText}; })();\n"
    )


def _tier_locale_prelude(js: str) -> str:
    """Load the real locale helper before rendering isolated Tier List code."""
    return js[js.index("const tierIsGerman") : js.index("const COMMANDER")]


def test_the_tierliste_has_no_overall_rating_left() -> None:
    """Q1-b3 (#1678, E15 Q1): the overall rating v1 left the tier list. No toggle button, panel,
    sort key, style or server field of it remains; the bar keeps the usage button for Q1-b5
    (#1680), and a remembered sort of the removed rating is no sort option any more (the page
    falls back to the index sort)."""
    html = (STATIC / "tierliste.html").read_text(encoding="utf-8")
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    css = (STATIC / "tierliste.css").read_text(encoding="utf-8")
    for token in ("rk-overall", "overall-panel", 'data-ranking="overall"', "Gesamtrating"):
        assert token not in html, token
    for token in (
        "overall_meta",
        "overallOf",
        "overallColumns",
        "renderOverallPanel",
        "overall-hint",
        "setRanking",
        "studio.tier.ranking",
        '"overall_rank"',
        "CRIT_SORT",
        "Gesamtrating",
    ):
        assert token not in js, token
    for token in ("#overall-panel", ".ocell", ".oscore", ".overall-reason", "crit-head"):
        assert token not in css, token
    toggle = html.split('id="ranking-toggle"', 1)[1].split("</span>\n  <span", 1)[0]
    assert 'id="rk-usage"' in toggle and ">Usage</button>" in toggle
    assert toggle.count("<button") == 1
    # a stored sort key is only restored when it is still a sort option
    assert "SORTS.some((item) => item[0] === savedSort)" in js
    sorts = js[js.index("const SORTS = [") : js.index("];", js.index("const SORTS = ["))]
    for gone in ('"overall"', '"overall_rank"', "crit:"):
        assert gone not in sorts, gone
    # No sort key for the model judgement "Kartenverständnis" either: sorting by it would be a
    # rating through the back door (review of #1691/#1696). The keys are read from the array.
    sort_keys = re.findall(r'^\s*\["([^"]+)",', sorts, flags=re.MULTILINE)
    # Usage is counted n/N only: no strength/confidence sort keys (Block 3, #2108).
    assert "strength" not in sort_keys and "confidence" not in sort_keys
    assert "spread" in sort_keys and "rolerank" not in sort_keys and len(sort_keys) >= 9
    for key in sort_keys:
        for token in ("understanding", "kartenverst", "urteil", "rubric", "judgement"):
            assert token not in key.casefold(), key
    # positive case: the judgement column and its constants stay, they are only no sort key
    assert "const UNDERSTANDING_NAME" in js and "understandingColumns()" in js
    # the judgement column uses the number contract component of B3
    assert html.index('<script src="zahl.js">') < html.index('<script src="tierliste.js">')


def _understanding_node_prelude() -> str:
    """The real number contract component (zahl.js), the real constants and judgement block of
    tierliste.js (cut out by their markers) and a small stub of h() and the page state."""
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    zahl = (STATIC / "zahl.js").read_text(encoding="utf-8")
    lines = js.splitlines()
    nf_line = next(line for line in lines if line.startswith("const nf = "))
    head_line = next(line for line in lines if line.startswith("const plainHead = "))
    constants = js[js.index("const UNDERSTANDING_NAME") : js.index("const SORTS = [")]
    block = js[js.index("// ---------- rubric v2 judgement") : js.index("// ---------- pool view")]
    stub = """
const h = (tag, props, ...kids) => { const node = {tag, props: props || {}, kids: [],
  append(...more) { this.kids.push(...more.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); }};
  node.append(...kids); return node; };
const text = (n) => (n === null || n === undefined ? '' : typeof n === 'object' ? n.kids.map(text).join(' ') : String(n));
const figure = (id, wert, klasse = 'URTEIL') => ({id: 'kartenverstaendnis:' + id, bezeichnung: 'H Gesamtwert (0 bis 100)', wert,
  einheit: 'Punkte', n: null, N: null, bezug: null, intervall: null, klasse, kohorte: 'Chulane, Teller of Tales · Bracket 3 (Annahme der Rater)',
  quelle: 'Rubrik v2.1 (chulane-rubric-v2.1), Modell-Rater Stufe large, 1 Bewerter', stand_datum: null,
  hinweise: ['Rater-Vertrauen high (Selbstauskunft)', 'nicht gegen Spielergebnisse validiert']});
const field = (zahlen, extra) => ({verfuegbar: true, grund: null, name: 'Kartenverständnis (Modellurteil)', kriterium: 'H',
  n_bewertet: zahlen.length, n_gesamt: 3, herkunft: {version: 'v2.1', rubric: 'chulane-rubric-v2.1'}, zahlen, ...extra});
const setup = (result, view = 'commander', status = 'ready') => { globalThis.state = {view, strength: {status, result}}; };
const cards = [{card_id: 'A'}, {card_id: 'B'}, {card_id: 'C'}];
const titleOf = (n) => (n && typeof n === 'object' ? (n.props && n.props.title) || n.kids.map(titleOf).find(Boolean) || '' : '');
const view = () => { const columns = understandingColumns();
  return {heads: columns.map((c) => text(c.head())), cells: columns.length ? cards.map((card) => text(columns[0].cell(card))) : [],
    titles: columns.length ? cards.map((card) => titleOf(columns[0].cell(card))) : [],
    hint: understandingHint().map(text).join(' ')}; };
"""
    return (
        _ui_helpers_prelude()
        + _tier_locale_prelude(js)
        + zahl
        + "\n"
        + nf_line
        + "\n"
        + head_line
        + "\n"
        + constants
        + "\n"
        + block
        + "\n"
        + stub
    )


def test_the_judgement_column_is_only_shown_for_chulane_with_class_urteil() -> None:
    """Q1-b3 (#1678, E5): the column "Kartenverständnis (Modellurteil)" runs through the real
    StudioZahl.zelle with the class URTEIL. It appears only while the server sends the field
    (Chulane) and says it is available; a card without a figure is "unbekannt", never 0; for
    another commander (no field), the global view and an unavailable field there is no column;
    a figure of another class shows no number (classes are never mixed in one column)."""
    script = (
        _understanding_node_prelude()
        + """
const out = {};
setup({kartenverstaendnis: field([figure('A', 90), figure('C', 0)])});
out.chulane = view();
setup({cards: []});
out.other = view();
setup({kartenverstaendnis: field([figure('A', 90)])}, 'global');
out.global = view();
setup({kartenverstaendnis: field([figure('A', 90)])}, 'commander', 'loading');
out.loading = view();
setup({kartenverstaendnis: field([], {verfuegbar: false, grund: 'Kartenverständnis gilt für Bracket 3', herkunft: null})});
out.unavailable = view();
setup({kartenverstaendnis: field([{...figure('A', 90, 'GEZÄHLT'), n: 9, N: 10, bezug: 'Decks (mit Karte / gesamt)'}])});
out.mixed = view();
console.log(JSON.stringify(out));
"""
    )
    result = _node_json(script)
    assert isinstance(result, dict)
    chulane = result["chulane"]
    assert chulane["heads"] == ["Card Understanding (Model Judgment)"]
    a, b, c = chulane["cells"]
    # WP-6 (T1): a compact cell; the shared origin stands once, visible, above the table and every
    # cell carries its own origin and notes in the tooltip
    assert a.startswith("90") and "Modellurteil" in a and "Quelle:" not in a
    assert (
        "Quelle: Rubrik v2.1" in chulane["titles"][0] and "Kohorte: Chulane" in chulane["titles"][0]
    )
    assert "nicht gegen Spielergebnisse validiert" in chulane["titles"][0]
    assert b == "unbekannt"  # no figure: unknown, never 0
    assert c.startswith("0") and "Modellurteil" in c  # a real 0 stays a real 0
    assert "2 of 3 cards rated" in chulane["hint"] and "v2.1" in chulane["hint"]
    assert "Source: Rubrik v2.1" in chulane["hint"] and "Cohort: Chulane" in chulane["hint"]
    assert "Not validated against game outcomes" in chulane["hint"]
    for case in ("other", "global", "loading"):
        assert result[case] == {"heads": [], "cells": [], "titles": [], "hint": ""}, case
    unavailable = result["unavailable"]
    assert unavailable["heads"] == [] and "unavailable" in unavailable["hint"]
    assert "Bracket 3" in unavailable["hint"]
    mixed = result["mixed"]["cells"]
    assert mixed[0] == "Klasse passt nicht zur Spalte" and not mixed[0].startswith("90")
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    assert 'StudioZahl.zelle(h, figure, "URTEIL", { class: "understanding" }, { kompakt: true' in js


def test_the_tierliste_shows_exactly_one_tier_scale() -> None:
    """Q1-b5 (#1680, E2): the tier page has one lettered scale, the strength index S to D. The
    toggle of the relative tiers S to F and the spread level letters (S to D, U, F, with their
    names) are gone from page and script; the spread is n of N. "Gleiche Funktion" stays."""
    html = (STATIC / "tierliste.html").read_text(encoding="utf-8")
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    for token in ("tier-mode-toggle", 'id="tm-rel"', 'id="tm-abs"', "data-tier-mode", "(S\u2013F)"):
        assert token not in html, token
    for token in (
        "tier-mode-toggle",
        "data-tier-mode",
        "tierMode",
        "TIER_MODE_KEY",
        "studio.tier.mode",
        "relative_tier",
        "relative_rank",
        "level_name",
        "LEVEL_RANK",
        "spread_level",
        "item.level",
        "S\u2013F",
        "sehr häufig",
        "Verbreitung unbekannt (U)",
        "data.params.cuts",
    ):
        assert token not in js, token
    spread_filter = html.split('<select id="spread-filter"', 1)[1].split("</select>", 1)[0]
    assert re.findall(r'<option value="([^"]*)"', spread_filter) == [
        "",
        "counted",
        "unknown",
        "filter",
    ]
    # the one scale and the kept comparison
    assert "counted n/N per source, descriptive only" in html and 'id="rk-usage"' in html
    assert 'id="rank-group-toggle"' not in html and 'id="rg-function"' not in html
    # the badge shows the index (S to C) or, in tier D, the band of places of the tie group (WP-6, T4)
    assert 'cell("stick-1", spreadCell)' in js and "Strength Index (estimate" not in js


def _pool_view_node_prelude() -> str:
    """The real zahl.js and ui.js helpers, the real reason names and the pool view block of
    tierliste.js (cut out by its markers), with a small h() stub."""
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    zahl = (STATIC / "zahl.js").read_text(encoding="utf-8")
    reasons = next(line for line in js.splitlines() if line.startswith("const REASON_NAMES = "))
    block = js[js.index("// ---------- pool view") : js.index("function spreadCell(card) {")]
    stub = """
const h = (tag, props, ...kids) => ({tag, props: props || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)});
const text = (n) => (n === null || n === undefined ? '' : typeof n === 'object' ? n.kids.map(text).join(' ') : String(n));
const universe = {profile: 'alle', snapshot_id: 'universe:abc', denominator: 43, below_min_universe: false, subset_note: null};
const item = (extra) => ({card_id: 'c1', matched: true, filter_card: false, hits: 20, denominator: 43, share: 20 / 43, reason: 'SHARE_COUNTED', ...extra});
const show = (it, uni = universe) => { const figure = spreadFigure(it, uni);
  return {known: spreadKnown(it, uni), figure, errors: figure ? StudioZahl.pruefe(figure) : null, text: figure ? text(StudioZahl.knoten(h, figure)) : null}; };
"""
    return (
        _ui_helpers_prelude()
        + _tier_locale_prelude(js)
        + zahl
        + "\n"
        + reasons
        + "\n"
        + block
        + "\n"
        + stub
    )


def test_the_pool_view_shows_n_of_n_as_a_counted_number_contract() -> None:
    """Q1-b5 (#1680): the pool view "Nutzung n/N" is one GEZÄHLT figure of the real zahl.js:
    n of N decks with the universe as cohort and origin. Unmatched and below ``min_universe``
    the share is "unbekannt", never 0 (n/N stays visible); a filter card gets no figure; a
    remembered filter with a level letter falls back to "all"."""
    script = (
        _pool_view_node_prelude()
        + """
const out = {
  counted: show(item()),
  malformed: [item({hits: 44}), item({denominator: 99}), item({hits: null}), item({share: NaN}),
    item({share: 0}), item({hits: -1}), item({hits: 1.1}), undefined].map(it => spreadKnown(it, universe)),
  unmatched: show(item({matched: false, hits: null, share: null, reason: 'NAME_NOT_FOUND_IN_UNIVERSE'})),
  small: show(item({hits: 20, denominator: 20, share: 1, reason: 'UNIVERSE_TOO_SMALL'}), {...universe, denominator: 20, below_min_universe: true}),
  filter: show(item({filter_card: true, share: null, reason: 'FILTER_CARD'})),
  empty: show(item({matched: false, hits: null, share: null, denominator: 0, reason: 'UNIVERSE_EMPTY'}), {...universe, denominator: 0}),
  restore: ['S', 'U', 'F', 'unknown', 'counted', 'filter', '', undefined, 'toString'].map((v) => spreadFilterValue(v)),
};
console.log(JSON.stringify(out));
"""
    )
    result = _node_json(script)
    assert isinstance(result, dict)
    assert result["malformed"] == [False] * 8
    counted = result["counted"]
    assert counted["known"] is True and counted["errors"] == []
    assert counted["figure"]["klasse"] == "GEZÄHLT" and counted["figure"]["einheit"] == "Anteil"
    assert (counted["figure"]["n"], counted["figure"]["N"]) == (20, 43)
    assert counted["text"].startswith("46,5 %") and "gezählt" in counted["text"]
    assert "n/N 20 / 43 Decks" in counted["text"] and "Kohorte: Universe alle" in counted["text"]
    assert "snapshot universe:abc, date unknown" in counted["text"]
    assert "as of universe:abc" not in counted["text"]
    for case in ("unmatched", "small", "empty"):
        shown = result[case]
        assert shown["known"] is False and shown["errors"] == [], case
        assert shown["figure"]["wert"] is None and shown["text"].startswith("unbekannt"), case
        assert not shown["text"].startswith("0"), case
    assert "n/N unbekannt / 43 Decks" in result["unmatched"]["text"]
    assert "n/N 20 / 20 Decks" in result["small"]["text"]  # the count stays, the share is unknown
    assert result["filter"] == {"known": False, "figure": None, "errors": None, "text": None}
    assert result["restore"] == ["", "", "", "unknown", "counted", "filter", "", "", ""]
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    assert "StudioZahl.knoten(h, spreadFigure(item, universe))" in js
    assert '$("spread-filter").value = spreadFilterValue(cfg.spread);' in js


def test_the_usage_ranking_button_is_only_enabled_for_a_ready_commander_index() -> None:
    """The usage button ``rk-usage`` is fixed in the page; ``syncRankingToggle`` disables it while
    the index loads, without an index map and in the global view (the check the removed toggle
    test of Q1-b3 covered; review of #1691/#1696)."""
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    block = js[js.index("function syncRankingToggle() {") : js.index("function syncRanking() {")]
    script = (
        block
        + """
const buttons = [{disabled: null}];
let present = true;
const $ = (id) => (id === 'ranking-toggle' && present ? {querySelectorAll: (sel) => (sel === 'button[data-ranking]' ? buttons : [])} : null);
const run = (status, map, view) => { globalThis.state = {view, strength: {status, map}}; buttons[0].disabled = null; syncRankingToggle(); return buttons[0].disabled; };
const out = {
  loading: run('loading', null, 'commander'),
  ready: run('ready', new Map(), 'commander'),
  readyDeck: run('ready', new Map(), 'deck'),
  global: run('ready', new Map(), 'global'),
  noMap: run('ready', null, 'commander'),
  failed: run('error', new Map(), 'commander'),
};
present = false; globalThis.state = {view: 'commander', strength: {status: 'ready', map: new Map()}};
syncRankingToggle(); out.noBox = 'no error';
console.log(JSON.stringify(out));
"""
    )
    assert _node_json(script) == {
        "loading": True,
        "ready": False,
        "readyDeck": False,
        "global": True,
        "noMap": True,
        "failed": True,
        "noBox": "no error",
    }
    html = (STATIC / "tierliste.html").read_text(encoding="utf-8")
    assert 'id="rk-usage"' in html and "disabled" in html.split('id="rk-usage"', 1)[1].split(">")[0]


def test_static_files_send_cache_control_no_cache_and_keep_security_headers(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from owner_build_studio import StudioStore
    from owner_build_studio.web import create_app

    folder = tmp_path / "studio"
    store = StudioStore.open(folder)
    store.connection.execute(
        "INSERT OR IGNORE INTO source(source_id, data_class, title, sha256, imported_at) "
        "VALUES ('s1', 'DERIVED_DESCRIPTIVE', 's1', 'h', '2026-11-18')"
    )
    store.connection.execute(
        "INSERT INTO card(card_id, oracle_id, oracle_name, color_identity, source_id) "
        "VALUES ('card:1', 'o1', 'Sol Ring', 'C', 's1')"
    )
    store.connection.execute(
        "INSERT INTO scryfall_card(oracle_id, scryfall_id, name, front_name, layout,"
        " color_identity, commander_legality, keywords, produced_mana, image_front, source_id) "
        "VALUES ('o1', 'scry1', 'Sol Ring', 'Sol Ring', 'normal', '', 'legal', '[]', '[]',"
        " 'https://cards.scryfall.io/normal/front/a/b/ab.jpg', 's1')"
    )
    store.connection.commit()
    store.close()

    with TestClient(create_app(folder), base_url="http://127.0.0.1") as client:
        static_resp = client.get("/app.js")
        assert static_resp.status_code == 200
        assert static_resp.headers.get("cache-control") == "no-cache"
        etag = static_resp.headers.get("etag")
        assert etag
        assert static_resp.headers.get("content-security-policy")
        assert static_resp.headers.get("x-content-type-options") == "nosniff"
        assert static_resp.headers.get("referrer-policy") == "no-referrer"

        not_modified = client.get("/app.js", headers={"If-None-Match": etag})
        assert not_modified.status_code == 304
        assert not_modified.headers.get("cache-control") == "no-cache"
        assert not_modified.headers.get("content-security-policy")
        assert not_modified.headers.get("x-content-type-options") == "nosniff"
        assert not_modified.headers.get("referrer-policy") == "no-referrer"

        api_resp = client.get("/api/status")
        assert api_resp.status_code == 200
        assert api_resp.headers.get("cache-control") == "no-store"

        img_resp = client.get("/img/card:1", follow_redirects=False)
        assert img_resp.status_code == 302
        assert img_resp.headers.get("cache-control") == "max-age=604800"


def test_studio_ui_deduplicates_status_and_layers_and_retries_after_failure() -> None:
    """#1564: StudioUI.request shares /api/status and /api/layers GET promises, runs them
    concurrently in dataState, evicts rejections on failure, and resets via clearSharedCache."""
    ui_source = (STATIC / "ui.js").read_text(encoding="utf-8")
    assert "StudioUI.clearSharedCache()" in (STATIC / "daten.js").read_text(encoding="utf-8")
    script = f"""
const vm = require("vm");
const calls = [];
let failNext = false, inFlight = 0, maxPar = 0, track = false;
const statusBody = {{ freshness: null, source_layers: [], bridge_qualification: {{ status: "ALIGNED_WITH_SEALED_EPOCH" }} }};
const layersBody = {{ layers: [{{ key: "inventory", layer: "Sammlung", rows: 10, covered: 10, pool: 10, status: "COMPLETE" }}], pool_size: 10 }};
const ctx = {{
  console, Promise, Map, Set, Error, Number, Math, Array, Object, String, Boolean, JSON, encodeURIComponent,
  localStorage: {{ getItem: () => null, setItem() {{}} }}, location: {{ pathname: "/index.html" }},
  window: {{ matchMedia: () => ({{ matches: false }}) }},
  document: {{ documentElement: {{ dataset: {{}} }}, addEventListener() {{}}, querySelectorAll: () => [], getElementById: () => null,
    createElement: (t) => ({{ tagName: t.toUpperCase(), className: "", children: [], setAttribute() {{}}, hasAttribute: () => false, addEventListener() {{}}, append(...n) {{ this.children.push(...n); }}, replaceChildren(...n) {{ this.children = n; }} }}) }},
  fetch: (path, opts) => {{
    calls.push({{ path, method: (opts && opts.method) || "GET" }});
    if (track) {{ inFlight += 1; maxPar = Math.max(maxPar, inFlight); }}
    return new Promise((res, rej) => setTimeout(() => {{
      if (track) inFlight -= 1;
      if (path === "/api/status" && failNext) {{ failNext = false; rej(new Error("boom")); return; }}
      const body = path.startsWith("/api/layers") ? layersBody : path === "/api/status" ? statusBody : {{ n: calls.length }};
      res({{ ok: true, status: 200, statusText: "OK", json: async () => body }});
    }}, 5));
  }},
}};
vm.createContext(ctx);
vm.runInContext({json.dumps(ui_source)} + "\\nglobalThis.StudioUI = StudioUI;", ctx);
(async () => {{
  const UI = ctx.StudioUI, host = {{ replaceChildren() {{}} }}, count = (p) => calls.filter((c) => c.path === p).length;
  const [s1, s2] = await Promise.all([UI.request("/api/status"), UI.request("/api/status")]);
  const s3 = await UI.request("/api/status");
  const [l1, l2] = await Promise.all([UI.request("/api/layers?commander=Chulane"), UI.request("/api/layers?commander=Chulane")]);
  await UI.dataState(host, "Chulane");
  const shared = [count("/api/status"), count("/api/layers?commander=Chulane")];
  UI.clearSharedCache(); track = true; await UI.dataState(host, "Chulane"); track = false;
  const refreshed = [count("/api/status"), count("/api/layers?commander=Chulane")];
  UI.clearSharedCache(); failNext = true;
  let failedOnce = false;
  try {{ await UI.request("/api/status"); }} catch (_) {{ failedOnce = true; }}
  const recovered = await UI.request("/api/status");
  const [d1, d2] = [await UI.request("/api/decks"), await UI.request("/api/decks")];
  console.log(JSON.stringify([
    JSON.stringify(s1) === JSON.stringify(s2) && JSON.stringify(s2) === JSON.stringify(s3),
    JSON.stringify(l1) === JSON.stringify(l2), shared, refreshed, maxPar, failedOnce,
    Boolean(recovered && recovered.bridge_qualification), count("/api/decks"), d1.n !== d2.n,
  ]));
}})();
"""
    assert _node_json(script) == [True, True, [1, 1], [2, 2], 2, True, True, 2, True]


def test_tierliste_init_parallelizes_independent_requests_and_keeps_equivalence() -> None:
    """#1564: tierliste.js starts independent fetches in parallel, fires strength once after
    universe without waiting for evidence/decks, keeps loading state, and preserves equivalence."""
    js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    rhead = js[
        js.index("function render(keepScroll = true) {") : js.index("const cards = visibleCards();")
    ]
    assert rhead.index("if (!state.data) return;") < rhead.index("body.replaceChildren();")
    slices = [
        ("async function selectUniverse(name) {", "// ---------- counted usage data ----------"),
        ("async function initStrength() {", "// ---------- data state banner ----------"),
        ("async function dataBanner() {", "// ---------- loading ----------"),
        ("async function loadEvidence() {", "// ---------- marks and deck from the table"),
        ("async function loadRoleAudit() {", "async function setView(view) {"),
        ("async function setView(view) {", "function renderTabs() {"),
    ]
    tier_error = js[js.index("const tierError") : js.index("const fail")]
    parts = "\n".join(
        [_tier_locale_prelude(js), tier_error, *(js[js.index(a) : js.index(b)] for a, b in slices)]
    )
    init_tail = js[js.index("await StudioCommander.fill(") : js.index("init().catch(")].rsplit(
        "}", 1
    )[0]
    script = f"""
const harness = {json.dumps(parts)}, tailCode = {json.dumps(init_tail)};
async function runOrder(delays) {{
  let strengthCalls = 0, strBeforeEv = false, strBeforeDecks = false, evDone = false, decksDone = false, anyDone = false;
  const wave1 = new Set(), snaps = [], els = new Map(), noop = () => {{}};
  const $ = (id) => {{ if (!els.has(id)) els.set(id, {{ id, value: "", hidden: false, options: [], children: [], classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }}, addEventListener() {{}}, replaceChildren(...k) {{ this.children = k; if (k.length && k[0] && k[0].props && k[0].props.value !== undefined) this.value = k[0].props.value; }}, append(...k) {{ this.children.push(...k); }} }}); return els.get(id); }};
  $("pool-body").replaceChildren("LOADING");
  const COMMANDER = "Chulane, Teller of Tales";
  const state = {{ view: "commander", ticket: 0, data: null, pool: new Map(), marks: new Map(), decks: [], deckCards: new Map(), deckLoaded: false, deckLoadTicket: 0, deckRoles: {{}}, roleAudit: null, cohortShapes: [], universe: {{ ticket: 0, name: "", profiles: [], options: null, summary: null, spread: null }}, strength: {{ status: "idle", meta: null, profiles: [], counted: [], settings: null, result: null, map: null, ticket: 0 }} }};
  const render = () => {{ if (!state.data) return; snaps.push({{ cards: state.data.cards.map((c) => c.card_id), marks: [...state.marks.keys()].sort(), deck: [...state.deckCards.keys()].sort(), universe: state.universe.name, strengthProfile: state.strength.settings ? state.strength.settings.universe_profile : null, strengthReady: state.strength.status === "ready" }}); }};
  const refreshStrength = async () => {{
    strengthCalls += 1; if (!evDone) strBeforeEv = true; if (!decksDone) strBeforeDecks = true;
    await new Promise((r) => setTimeout(r, delays.strength || 5));
    state.strength.result = {{ cards: [{{ card_id: "c1", tier: "S" }}] }}; state.strength.status = "ready"; render();
  }};
  const replies = {{
    "/api/evidence": () => ({{ cards: [{{ card_id: "c1", group: "Creature", roles: ["ramp"] }}] }}),
    "/api/marks": () => ({{ c1: {{ favorite: true, excluded: false, note: "top" }} }}),
    "/api/universe/profiles": () => ([{{ name: "u1" }}]), "/api/universe/options": () => ({{ ok: true }}),
    "/api/universe/spread": () => ({{ universe: "u1", cards: [{{ card_id: "c1" }}] }}),
    "/api/decks": () => ([{{ deck_id: "d1", name: "Chulane", commanders: [COMMANDER], branches: [{{ branch: "main", revision_id: "r1" }}] }}]),
    "/api/revisions/r1": () => ({{ cards: [{{ card_id: "c1", zone: "main", quantity: 1 }}], roles: {{}} }}),
    "/api/strength/presets": () => ({{ layers: [], recommended: {{ universe_source: "auto" }} }}),
    "/api/strength/profiles": () => [], "/api/universe/counted": () => [], "/api/roles/audit": () => ({{ rows: [] }}),
    "/api/data-report": () => ({{ corpus: {{ card_rows_without_oracle_id: {{ count: 0, of: 10 }} }} }}),
  }};
  const api = (path) => {{
    const key = path.split("?")[0]; if (!anyDone) wave1.add(key);
    return new Promise((res) => setTimeout(() => {{
      anyDone = true; if (key === "/api/evidence") evDone = true; if (key === "/api/decks") decksDone = true;
      res(replies[key] ? replies[key]() : key.startsWith("/api/universe/profiles/") ? {{ decks: 50 }} : key.endsWith("/draft") ? {{ draft: null }} : []);
    }}, delays[key] !== undefined ? delays[key] : 5));
  }};
  const names = "COMMANDER,state,$,StudioCommander,StudioUI,h,nf,typeLabel,cardRoles,roleName,rememberedUniverse,rememberUniverse,fillUniverseSelect,renderUniversePanel,fillSortOptions,withDefaults,renderStrengthPanel,renderTierBar,syncRanking,renderNotice,renderRoleAuditPanel,updateMethodHint,fillBranches,toast,fail,render,refreshStrength,api".split(",");
  const fn = new Function(...names, harness + "\\nreturn (async () => {{\\n" + tailCode + "\\n}})();");
  await fn(COMMANDER, state, $, {{ fill: async () => {{}} }}, {{ recall: () => "", remember: noop, germanError: String, dataState: async () => {{}} }},
    (tag, props, ...kids) => ({{ tag, props, kids }}), String, (x) => x, (c) => c.roles || [], (x) => x,
    () => "u1", noop, noop, noop, noop, (x) => ({{ ...x }}),
    noop, noop, noop, noop, noop, noop,
    () => {{ $("branch-select").options = [{{ value: "main" }}]; $("branch-select").value = "main"; }},
    noop, (e) => {{ throw e; }}, render, refreshStrength, api);
  return {{ wave1: [...wave1].sort(), strengthCalls, strBeforeEv, strBeforeDecks, loadingPreserved: $("pool-body").children[0] === "LOADING", finalSnap: snaps[snaps.length - 1] }};
}}
(async () => {{
  const slow = await runOrder({{ "/api/evidence": 60, "/api/decks": 60, "/api/marks": 30, "/api/universe/profiles": 5, "/api/universe/options": 5, "/api/strength/presets": 5, "/api/strength/profiles": 5, "/api/universe/counted": 5, strength: 5 }});
  const fast = await runOrder({{ "/api/evidence": 5, "/api/decks": 5, "/api/marks": 40, "/api/universe/profiles": 30, "/api/universe/options": 30, "/api/strength/presets": 30, "/api/strength/profiles": 30, "/api/universe/counted": 30, strength: 10 }});
  console.log(JSON.stringify({{ slow, fast }}));
}})();
"""
    result = _node_json(script)
    assert isinstance(result, dict)
    slow, fast = result["slow"], result["fast"]
    expected_w1 = [
        "/api/marks",
        "/api/evidence",
        "/api/roles/audit",
        "/api/universe/profiles",
        "/api/universe/options",
        "/api/decks",
        "/api/strength/presets",
        "/api/universe/counted",
        "/api/data-report",
    ]
    assert set(expected_w1).issubset(set(slow["wave1"])), slow["wave1"]
    assert slow["strengthCalls"] == 1 and fast["strengthCalls"] == 1
    assert slow["strBeforeEv"] and slow["strBeforeDecks"] and slow["loadingPreserved"]
    expected_snap = {
        "cards": ["c1"],
        "marks": ["c1"],
        "deck": ["c1"],
        "universe": "u1",
        "strengthProfile": "u1",
        "strengthReady": True,
    }
    assert slow["finalSnap"] == fast["finalSnap"] == expected_snap


def test_home_page_reserves_layout_space_against_cls() -> None:
    """#1567: app.css reserves dimensions for async headers, filters, data-state and deck tabs
    so populating the home page does not cause large layout shifts, with no inline styles."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    for required in (
        "#top{min-height:",
        "#data-state{min-height:",
        "#color-filter{min-width:",
        "#bracket-bar{flex:1 0 100%;min-height:",
        "#quick-filter-presets{flex:1 0 100%;min-height:",
        "#view-toggle{min-width:",
        "#deck-tabs{min-height:",
        "#pool>#filters{min-height:",
    ):
        assert required in css, f"missing CLS layout reservation rule: {required}"
    base = (STATIC / "base.css").read_text(encoding="utf-8")  # the shell lives in base.css (#1167)
    for required in (
        "#brand{min-height:",
        "#brand #commander-select{min-width:",
        "#brand #theme-toggle{min-width:",
    ):
        assert required in base, f"missing CLS layout reservation rule: {required}"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "style=" not in html


def test_wishlist_js_behavior_and_static_guards() -> None:
    """#1636 / #1187: StudioWishlist pure helpers (ownership summary, wishlist text without
    prices, literal Oracle Superfriends filters) run in node and respect all static guards."""
    wishlist_js = (STATIC / "wishlist.js").read_text(encoding="utf-8")
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    assert html.index('src="wishlist.js"') < html.index('src="app.js"')
    assert 'id="f-unowned"' in html
    assert "include_unowned=true" in app_js
    assert "Purchase candidate (0 owned)" in app_js
    assert "Copy purchase list" in app_js
    # n/N (#1648): both counts over the 100 cards of a Commander deck, with their origin.
    assert (
        '`${buildCopy("Owned: ", "Im Besitz: ")}${StudioUI.num(ownership.owned, 0)}'
        '${buildCopy("/100 · To purchase: ", "/100 · Zukauf: ")}'
        "${StudioUI.num(ownership.missing, 0)}/100`"
    ) in app_js
    assert "a Commander deck has 100" in app_js
    # Collection and Zukauf cards are counted apart for the simulator readiness.
    assert "pool.sim_readiness_unowned" in app_js

    for name, src in (("wishlist.js", wishlist_js), ("index.html", html)):
        for forbidden in ("innerHTML", "outerHTML", "style=", 'setAttribute("style"', ".toFixed("):
            assert forbidden not in src, f"{name}: {forbidden}"
    for sink in ("document.", "window.", "fetch(", "eval("):
        assert sink not in wishlist_js, sink

    script = """
const W = require('./wishlist.js');
const pool = new Map([
  ['c1', { card_id: 'c1', name: 'Sol Ring', owned: 1, in_collection: true, type_line: 'Artifact', oracle_text: '{T}: Add {C}{C}.' }],
  ['c2', { card_id: 'c2', name: 'Teferi, Hero of Dominaria', owned: 0, in_collection: false, type_line: 'Legendary Planeswalker — Teferi', oracle_text: '+1: Draw a card.' }],
  ['c3', { card_id: 'c3', name: 'Flux Channeler', owned: 0, in_collection: false, type_line: 'Creature — Human Wizard', text: 'Whenever you cast a noncreature spell, proliferate.' }],
  ['c4', { card_id: 'c4', name: 'Forest', owned: 2, in_collection: true, type_line: 'Basic Land — Forest', oracle_text: '' }],
]);
const deck = [
  { card_id: 'c1', quantity: 1 },
  { card_id: 'c2', quantity: 1 },
  { card_id: 'c3', quantity: 1 },
  { card_id: 'c4', quantity: 4 },
];
const extra = new Map(Object.entries({
  k1: { text: 'Put a +1/+1 counter on target creature.' },
  k2: { oracle_text: 'Teferi enters with five loyalty counters.' },
  k3: { text: 'Remove a counter from target permanent.' },
  k4: { text: 'Counter target spell.' },
  k5: { text: 'Counter that spell unless its controller pays {1}. Counter a spell.' },
  k6: { text: 'Whenever you cast a spell, counter it. Then put two charge counters on this.' },
  k7: { text: '' },
  k15: { text: 'Loyalty abilities of planeswalkers you control cost {1} less.' },
  k8: { roles: ['ramp', 'board_wipe'] },
  k9: { roles: ['removal'] },
  k10: { roles: [] },
  k11: { produced_mana: 'WUBRG' },
  k12: { produced_mana: 'WUBR' },
  k13: { produced_mana: 'C' },
  k14: {},
}));
const invalid = ["u0", " ", "Name\\n2 Other", "scryfall:x", "CARD:other", "card:project:0002",
  "c0de4555-55d2-48bd-ae6b-7901fd9db245"];
const mixed = W.summarizeDeckOwnership([...deck, ...invalid.map((_,i)=>({card_id:"u"+i,quantity:1,name:"Guess"}))],
  new Map([...pool, ...invalid.map((name,i)=>["u"+i,{owned:0,name,oracle_name:i===4?" Circle of Protection: Red ":null}])]));
const unresolved = [null, {}, {owned:false}, {owned:-1}, {owned:null}, {owned:1,in_collection:false}];
const partial = W.summarizeDeckOwnership([...deck, ...unresolved.map((_,i)=>({card_id:"u"+i,quantity:1}))],
  new Map([...pool, ...unresolved.map((value,i)=>["u"+i,value])]));
const summary = W.summarizeDeckOwnership(deck, pool);
const text = W.formatWishlistText(summary.missingCards);
console.log(JSON.stringify({
  mixed: [mixed.total, mixed.unknown, mixed.missing, mixed.unnamed,
    mixed.missingCards.map(item => item.name), W.formatWishlistText([{name:"key",card_id:"key",missing:1}])],
  partial: [partial.total, partial.unknown, partial.missing, unresolved.some(W.isUnowned),
    W.formatWishlistText(partial.missingCards) === text],
  total: summary.total,
  owned: summary.owned,
  missing: summary.missing,
  missingNames: summary.missingCards.map((c) => c.name),
  text,
  emptyText: W.formatWishlistText([]),
  pwMatch: W.matchesSuperfriendsFilter(pool.get('c2'), 'planeswalker'),
  pwNonMatch: W.matchesSuperfriendsFilter(pool.get('c3'), 'planeswalker'),
  prolifMatch: W.matchesSuperfriendsFilter(pool.get('c3'), 'proliferate'),
  prolifNonMatch: W.matchesSuperfriendsFilter(pool.get('c2'), 'proliferate'),
  missingMatch: W.matchesSuperfriendsFilter(pool.get('c2'), 'missing'),
  missingNonMatch: W.matchesSuperfriendsFilter(pool.get('c1'), 'missing'),
  counters: Object.fromEntries(['k1', 'k2', 'k3', 'k4', 'k5', 'k6', 'k7', 'k15'].map(
    (id) => [id, W.matchesSuperfriendsFilter(extra.get(id), 'counters')])),
  wipes: Object.fromEntries(['k8', 'k9', 'k10'].map(
    (id) => [id, W.matchesSuperfriendsFilter(extra.get(id), 'boardwipe')])),
  fiveColor: Object.fromEntries(['k11', 'k12', 'k13', 'k14'].map(
    (id) => [id, W.matchesSuperfriendsFilter(extra.get(id), 'fixing5c')])),
  unknownKind: W.matchesSuperfriendsFilter(pool.get('c1'), 'nonsense'),
}));
"""
    result = _node_json(script)
    assert result == {
        "mixed": [
            14,
            0,
            11,
            6,
            ["Circle of Protection: Red", "Flux Channeler", "Forest", "Teferi, Hero of Dominaria"],
            "",
        ],
        "partial": [13, 6, 4, False, True],
        "total": 7,
        "owned": 3,
        "missing": 4,
        "missingNames": ["Flux Channeler", "Forest", "Teferi, Hero of Dominaria"],
        "text": "1 Flux Channeler\n2 Forest\n1 Teferi, Hero of Dominaria",
        "emptyText": "",
        "pwMatch": True,
        "pwNonMatch": False,
        "prolifMatch": True,
        "prolifNonMatch": False,
        "missingMatch": True,
        "missingNonMatch": False,
        # the noun "counter" and "loyalty" match; the verb "counter target spell" does not
        "counters": {
            "k1": True,
            "k2": True,
            "k3": True,
            "k4": False,
            "k5": False,
            "k6": True,
            "k7": False,
            "k15": True,
        },
        # the tagger role only; a card without role data is unknown and does not match
        "wipes": {"k8": True, "k9": False, "k10": False},
        # all five letters; four colors, colorless and a missing field do not match
        "fiveColor": {"k11": True, "k12": False, "k13": False, "k14": False},
        "unknownKind": True,
    }
    for chip in ("counters", "boardwipe", "fixing5c"):
        assert f'sfChip("{chip}"' in app_js, chip
    assert (
        'if (dropped) toast(`${StudioUI.num(dropped, 0)}${buildCopy(" of ", " von ")}'
        "${StudioUI.num(mainEntries, 0)}" in app_js
    )  # useCards says what it left out (#1648)
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "async function ensureUnownedLoadedFor(" in app_js
    # Branch/history loads await their own hydration; concurrent foreign reads await
    # either an in-flight pool request or a new one before accepting a persisted stamp.
    assert app_js.count("await ensureUnownedLoadedFor(") >= 2
    adopt = app_js[
        app_js.index("async function adoptForeignDraft(") : app_js.index(
            'document.addEventListener("visibilitychange"'
        )
    ]
    assert "applying.hydration : ensureUnownedLoadedFor(cards)" in adopt
    assert adopt.index("await hydration;") < adopt.rindex("state.draftUpdatedAt = updatedAt")
    load = app_js[
        app_js.index("async function loadBranchNow(") : app_js.index("// The saved state of")
    ]
    assert "let cards = draft.draft ? draft.draft.cards : revision.cards;" in load
    assert load.index("await ensureUnownedLoadedFor(cards)") < load.index("useCards(")
    # #1738: app.js stores pool.unowned_selection and shows selected_by with English labels,
    # strictly via h() / textContent (no innerHTML).
    assert "innerHTML" not in app_js
    assert "state.unownedSelection = state.includeUnowned && pool.unowned_selection" in app_js
    for key, label in (
        ("corpus", "Deck corpus"),
        ("edhrec", "EDHREC"),
        ("planeswalker", "Planeswalker"),
        ("proliferate", "Proliferate"),
        ("in_saved_deck", "In saved deck"),
    ):
        assert f'{key}: "{label}"' in app_js or f'{key}: buildCopy("{label}", ' in app_js
    assert "unownedReasonsText(card)" in app_js
    assert "renderUnownedSelection();" in app_js
    assert (
        'h("p", { class: "note" }, buildCopy("Purchase selection: ", "Zukauf-Auswahl: ")' in app_js
    )

    sel_script = f"""
const fs = require('fs');
const src = fs.readFileSync({json.dumps(str(STATIC / "app.js"))}, 'utf8');
const StudioUI = {{ num: (n) => String(n) }};
const labelsBlock = src.slice(src.indexOf('const UNOWNED_REASON_LABELS = {{'), src.indexOf('function unownedReasonsText('));
const grab = (name) => {{
  const start = src.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('missing ' + name);
  let depth = 0, i = src.indexOf('{{', start);
  for (; i < src.length; i += 1) {{ if (src[i] === '{{') depth += 1; else if (src[i] === '}}' && --depth === 0) break; }}
  return src.slice(start, i + 1);
}};
eval(grab('buildCopy') + '\\n' + labelsBlock + '\\n' + grab('unownedReasonsText') + '\\n' + grab('formatUnownedSelection'));
console.log(JSON.stringify({{
  reasons: unownedReasonsText({{ selected_by: ['corpus', 'in_saved_deck'] }}),
  emptyReasons: unownedReasonsText({{ selected_by: [] }}),
  summary: formatUnownedSelection({{
    total: 7,
    min_corpus_pct: 2,
    corpus_denominator: 80,
    min_corpus_decks: 2,
    min_edhrec_denominator: 30,
    counts: {{ corpus: 3, edhrec: 2, planeswalker: 1, proliferate: 0, in_saved_deck: 1 }},
  }}),
}}));
"""
    sel_result = _node_json(sel_script)
    assert sel_result == {
        "reasons": "Deck corpus, In saved deck",
        "emptyReasons": "",
        "summary": (
            "Purchase selection: 7 cards · Deck corpus 3 (≥2/80) · EDHREC 2 (N≥30) "
            "· Planeswalker 1 · In saved deck 1"
        ),
    }


# ---- #1662: the pill and the list of single games say what a game is -------------------------

_COHORT_PRELUDE = f"""
const fs = require('fs');
const C = require('./cohort.js');
const read = (name) => fs.readFileSync({json.dumps(str(STATIC))} + '/' + name, 'utf8');
const grab = (src, name) => {{
  const start = src.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('missing ' + name);
  let depth = 0, i = src.indexOf('{{', start);
  for (; i < src.length; i += 1) {{ if (src[i] === '{{') depth += 1; else if (src[i] === '}}' && --depth === 0) break; }}
  return src.slice(start, i + 1);
}};
const SIM = {{cohort: 'SIMULATED_RESULT', played_seats: []}};
const HUMAN = {{cohort: 'PLAYED_GAME', played_seats: [0]}};
const UNKNOWN = {{cohort: 'UNKNOWN', played_seats: []}};
"""


def test_tam_guide_values_in_wishlist_js_only_for_tam_and_never_zero() -> None:
    """#1637: the TAM purchase list helpers. The gate is TAM plus Zukauf mode; a missing value
    is "unbekannt", never 0 (also the sum); unknown rows sort last; the budget filter is a
    per-card limit that counts what it hides; owned cards carry no value."""
    script = r"""
const W = require('./wishlist.js');
function h(tag, props, ...children) {
  const el = { tag, props: props || {}, children: [] };
  el.replaceChildren = (...kids) => { el.children = kids.flat(); };
  el.children = children.flat();
  return el;
}
const text = (el) => (el === null || el === undefined || el === false) ? '' : typeof el !== 'object' ? String(el) : el.children.map(text).join(' ');
const missing = [
  { card_id: 'a', name: 'Alpha Walker', missing: 1 },
  { card_id: 'b', name: 'Beta Key', missing: 2 },
  { card_id: 'c', name: 'Charlie Unknown', missing: 1 },
  { card_id: 'd', name: 'Delta Owned', missing: 1 },
  { card_id: 'e', name: 'Echo Zero', missing: 1 },
  { card_id: 'z', name: 'Aaa Unknown', missing: 1 },
];
const answer = { kind: 'Richtwert', source: 'Scryfall prices.eur (lokale Bulk-Datei)', notice: 'kein Angebot.', rule: 'r',
  snapshot: { bulk_date: '2026-11-20', date_basis: 'Dateiname', imported_at: 't', file_sha256: 'x', stale: false },
  cards: [
    { card_id: 'a', status: 'value', eur_cents: 123456 },
    { card_id: 'b', status: 'value', eur_cents: 250 },
    { card_id: 'c', status: 'unknown' },
    { card_id: 'd', status: 'owned', eur_cents: 999 },
    { card_id: 'e', status: 'value', eur_cents: 0 },
    { card_id: 'z', status: 'unknown' },
  ] };
const rows = W.tamPurchaseRows(missing, answer);
const names = (list) => list.map((r) => r.name);
const allUnknown = W.tamPurchaseRows(missing, { snapshot: null, cards: missing.map((c) => ({ card_id: c.card_id, status: 'unknown' })) });
const allAbsent = W.tamPurchaseRows(missing, { snapshot: null, cards: [] });
const view = W.tamPurchaseView(h, answer, missing, { sort: 'price-desc', budget: '' });
const emptyView = W.tamPurchaseView(h, { snapshot: null, cards: [] }, missing, { sort: 'name', budget: '' });
const filteredView = W.tamPurchaseView(h, answer, missing, { sort: 'name', budget: '5' });
console.log(JSON.stringify({
  gate: [W.tamPricesAllowed('Tam, the Possibility', true), W.tamPricesAllowed('Tam, the Possibility', false),
    W.tamPricesAllowed('Chulane, Teller of Tales', true), W.tamPricesAllowed('tam, the possibility', true),
    W.tamPricesAllowed('Tam, the Possibility', 'true')],
  fmt: [W.formatEur(123456), W.formatEur(5), W.formatEur(0), W.formatEur(null), W.formatEur(undefined), W.formatEur(-100), W.formatEur(1.5), W.formatEur('250')],
  budget: [W.parseBudget('12'), W.parseBudget('12,5'), W.parseBudget('0'), W.parseBudget(''), W.parseBudget('abc'), W.parseBudget('3.999'),
    W.parseBudget('1.000'), W.parseBudget('1.234,56'), W.parseBudget('10 €'), W.parseBudget('1,234'), W.parseBudget('12.505')],
  atLimit: names(W.filterTamBudget(rows, 250).rows),
  absent: W.tamPurchaseRows([{ card_id: 'q', name: 'Not Saved', missing: 1 }], answer).map((r) => [r.status, r.cents]),
  absentView: text(W.tamPurchaseView(h, answer, [{ card_id: 'q', name: 'Not Saved', missing: 1 }], { sort: 'name', budget: '' })),
  invalidView: text(W.tamPurchaseView(h, answer, missing, { sort: 'name', budget: '12,345' })),
  status: rows.map((r) => [r.status, r.cents]),
  asc: names(W.sortTamRows(rows, 'price-asc')),
  desc: names(W.sortTamRows(rows, 'price-desc')),
  byName: names(W.sortTamRows(rows, 'name')),
  filter: (({ rows: kept, hiddenOver, hiddenUnknown, hiddenOwned, active }) => [names(kept), hiddenOver, hiddenUnknown, hiddenOwned, active])(W.filterTamBudget(rows, 500)),
  owned: W.summarizeTamRows(rows).owned,
  noFilter: W.filterTamBudget(rows, null).rows.length,
  sum: W.tamSumText(W.summarizeTamRows(rows)),
  sumUnknown: W.tamSumText(W.summarizeTamRows(allUnknown)),
  sumAbsent: W.tamSumText(W.summarizeTamRows(allAbsent)),
  sumCentsUnknown: W.summarizeTamRows(allUnknown).sumCents,
  sumEmpty: W.tamSumText(W.summarizeTamRows([])),
  view: text(view),
  emptyView: text(emptyView),
  filteredView: text(filteredView),
}));
"""
    result = _node_json(script)
    assert result["gate"] == [True, False, False, False, False]
    assert result["fmt"] == [
        "1.234,56 €", "0,05 €", "unbekannt", "unbekannt", "unbekannt", "unbekannt", "unbekannt",
        "unbekannt",
    ]  # fmt: skip
    # German input: thousands dot and decimal comma; three decimals are unreadable
    assert result["budget"] == [
        1200, 1250, None, None, None, 399900, 100000, 123456, 1000, None, 1250500,
    ]  # fmt: skip
    assert result["atLimit"] == ["Beta Key"]  # a value equal to the limit stays in
    # a card the server did not answer (not in the saved list) is "absent", not unknown
    assert result["absent"] == [["absent", None]]
    assert "nicht im gespeicherten Deck (kein Preis)" in str(result["absentView"])
    assert "1 Karten stehen nicht in der gespeicherten Deckliste" in str(result["absentView"])
    assert "Budget „12,345“ nicht lesbar" in str(result["invalidView"])
    # owned: no value although the answer has one; a 0 value is unknown
    assert result["status"] == [
        ["value", 123456], ["value", 250], ["unknown", None], ["owned", None], ["unknown", None],
        ["unknown", None],
    ]  # fmt: skip
    # rows without a value come last in both directions, even "Aaa Unknown" (by name among them)
    assert result["asc"] == [
        "Beta Key",
        "Alpha Walker",
        "Aaa Unknown",
        "Charlie Unknown",
        "Delta Owned",
        "Echo Zero",
    ]
    assert result["desc"] == [
        "Alpha Walker",
        "Beta Key",
        "Aaa Unknown",
        "Charlie Unknown",
        "Delta Owned",
        "Echo Zero",
    ]
    assert result["byName"][0] == "Aaa Unknown"
    assert result["filter"] == [["Beta Key"], 1, 3, 1, True]
    assert result["noFilter"] == 6
    assert result["owned"] == 1
    # 1234,56 + 2 x 2,50; of the five cards to buy three have no value (two unknown, one zero);
    # the owned card is counted apart, never as "ohne Preis"
    assert result["sum"] == (
        "Summe (eingetragen, sonst Cardmarket-Preisführer, sonst Näherung): 1.239,56 € · "
        "0 von 5 Karten mit eingetragenem Preis · 0 Preisführer · 2 Näherung · "
        "3 von 5 Karten ohne Preis · 1 im Besitz (kein Preis)"
    )
    assert result["sumCentsUnknown"] is None  # no sum, not a sum of 0
    assert result["sumUnknown"] == (
        "Summe (eingetragen, sonst Cardmarket-Preisführer, sonst Näherung): unbekannt · "
        "0 von 6 Karten mit eingetragenem Preis · 0 Preisführer · 0 Näherung · "
        "6 von 6 Karten ohne Preis"
    )
    assert result["sumAbsent"] == (
        "Summe (eingetragen, sonst Cardmarket-Preisführer, sonst Näherung): unbekannt · "
        "0 von 0 Karten mit eingetragenem Preis · 0 Preisführer · 0 Näherung · "
        "0 von 0 Karten ohne Preis · 6 nicht im gespeicherten Deck (kein Preis)"
    )
    assert result["sumEmpty"] == (
        "Summe (eingetragen, sonst Cardmarket-Preisführer, sonst Näherung): unbekannt · "
        "0 von 0 Karten mit eingetragenem Preis · 0 Preisführer · 0 Näherung · "
        "0 von 0 Karten ohne Preis"
    )
    view = str(result["view"])
    assert (
        "Näherung aus Scryfall (Cardmarket-Preisführer, kein Filter Deutschland/Excellent)" in view
    )
    assert "Stand 2026-11-20" in view and "Kein Cardmarket-Preisführer importiert" in view
    assert "im Besitz (kein Preis)" in view and "unbekannt" in view
    assert view.index("Alpha Walker") < view.index("Beta Key") < view.index("Charlie Unknown")
    for shown in (view, str(result["emptyView"]), str(result["filteredView"])):
        assert "0,00 €" not in shown and " 0 €" not in shown
    assert "Kein Scryfall-Schnappschuss importiert: keine Näherung" in str(result["emptyView"])
    # the command the empty state names is the real one (python -m, not a missing alias)
    assert "python -m owner_build_studio import-tam-prices" in str(result["emptyView"])
    assert (
        "Summe (eingetragen, sonst Cardmarket-Preisführer, sonst Näherung): " + "unbekannt"
        in str(result["emptyView"])
    )
    assert (
        "Budgetfilter: 1 Karten über dem Höchstwert, 3 Karten ohne Preis und 1 im Besitz "
        "ausgeblendet." in str(result["filteredView"])
    )
    wishlist = (STATIC / "wishlist.js").read_text(encoding="utf-8")
    # only the planning functions named in the register: no cumulative pick, no cheapest offer
    # (Cardmarket stands only in the TAM block: test_price_wording_is_opened_only_for_the_one_tam_block)
    for forbidden in ("günstigst", "Angebot:", "kaufen", "Warenkorb", "wants"):
        assert forbidden.casefold() not in wishlist.casefold(), forbidden


def test_cohort_js_words_each_cohort_and_never_calls_an_unknown_game_simulated() -> None:
    out = _node_json(
        _COHORT_PRELUDE
        + """
const cases = {
  none: null, sim: SIM, human: HUMAN,
  humanTwo: {cohort: 'PLAYED_GAME', played_seats: [3, 1, 1, -2, 'x', 1.5]},
  humanNoSeat: {cohort: 'PLAYED_GAME', played_seats: []}, humanNoField: {cohort: 'PLAYED_GAME'},
  unknown: UNKNOWN, missing: {}, garbage: {cohort: 'simulated'}, nullCohort: {cohort: null},
  oldServer: {header: {human_seats: [0]}},
};
const pills = {}, marks = {};
for (const [name, record] of Object.entries(cases)) { pills[name] = C.pill(record); marks[name] = C.mark(record); }
console.log(JSON.stringify({pills, marks}));
"""
    )
    assert isinstance(out, dict)
    pills, marks = out["pills"], out["marks"]
    assert pills["sim"]["text"] == "simulated (AI on all seats)"
    assert pills["human"]["text"] == "played (Human at Seat 1), counts in no simulation figure"
    assert pills["humanTwo"]["text"] == (
        "played (Human at Seat 2, Seat 4), counts in no simulation figure"
    )
    for name in ("humanNoSeat", "humanNoField"):
        assert pills[name]["text"] == "played (Human), counts in no simulation figure", name
    assert pills["none"]["text"] == "Origin not known yet"
    # before the game is known, and for every cohort that is not readable, nothing is called a
    # simulation: "unknown" is never "simulated"
    for name in ("none", "unknown", "missing", "garbage", "nullCohort", "oldServer"):
        assert "simuliert" not in pills[name]["text"].lower(), name
        assert "AI on all" not in pills[name]["text"] + pills[name]["title"], name
    for name in ("unknown", "missing", "garbage", "nullCohort", "oldServer"):
        assert pills[name]["text"] == "Origin unknown, not counted as a simulation", name
    for name in ("human", "humanTwo", "humanNoSeat"):
        assert "simuliert" not in pills[name]["text"].lower(), name
        assert pills[name]["cls"] == "pill good"
    # the list of single games marks everything that is not a simulation
    assert marks["sim"] is None
    assert marks["human"]["text"] == "gespielt (Mensch)"
    assert "Sitz 1" in marks["human"]["title"]
    for name in ("unknown", "missing", "garbage", "oldServer"):
        assert marks[name]["text"] == "Herkunft unbekannt", name


# -- B2b (#1658): experiment view (experiments.js) ----------------------------------------

_APP_JS = r"""
const fs = require("fs");
const app = fs.readFileSync("app.js", "utf8");
const cut = (from, to) => app.slice(app.indexOf(from), app.indexOf(to));
const code = [
  cut("function buildCopy(", "const buildNum ="),
  cut("const BUILD_SERVER_COPY = {", "const BUILD_ISSUE_PATTERNS = {"),
  cut("let discardingStaleDraft = false;", "// Loads `target`"),
  cut("function openNewDeckModal() {", "function openImportDecklistModal() {"),
  // Save/load also update the finder scope, even when no finder is present in this fixture.
  cut("function recheckTamAbilityScope() {", "function renderList(body) {"),
  cut("function renderSaveState() {", "function changed() {").replace("function renderSaveState()", "function realRenderSaveState()"),
  cut("// The saved state of `branch` now", "function saveRevision("),
  cut("async function adoptForeignDraft() {", 'document.addEventListener("visibilitychange"'),
].join("\n");
// a small server with the contract of #1733: expected_parent must be the head (null = new)
let postedCards, revCards, server, posts, deletes, deleteExpected, deleteConflict, gets, toasts, failed, rendered, branchLoads, loadBranchArgs, historyShown, closed, deleteFails, onAfterPrecheck, onPost, busy, draftOf, order, boxes, midDiscard, lockedDuringPost, listNow, syncs, deleteDecks, draftReadDecks;
function resetAll() {
  server = { main: "deck@v", variant2: "deck@w" }; posts = []; deletes = []; deleteExpected = []; deleteConflict = false; gets = 0; toasts = []; failed = []; rendered = 0;
  branchLoads = 0; loadBranchArgs = []; historyShown = 0; closed = 0; deleteFails = false; onAfterPrecheck = null; onPost = null; busy = false; draftOf = {}; revCards = {}; postedCards = []; order = []; boxes = {}; midDiscard = null; lockedDuringPost = null; listNow = [{ card_id: "c1", zone: "main", quantity: 1 }]; syncs = 0; deleteDecks = []; draftReadDecks = [];
}
resetAll();
let createdDeckSeq = 0;
const COMMANDER = "Chulane, Teller of Tales";
const StudioCommander = { shortName: (name) => name.split(",")[0] };
let lastInputModal = null;
const openInputModal = (cfg) => { lastInputModal = cfg; };
const httpError = (status, detail) => Object.assign(new Error(detail), { status, detail });
const api = async (path, method, body) => {
  if (path === "/api/decks" && method === "POST") {
    const deckId = `d-new-${++createdDeckSeq}`;
    state.decks.push({ deck_id: deckId, branches: [{ branch: "main", revision_id: `rev@${deckId}` }] });
    return { deck_id: deckId };
  }
  if (path === "/api/decks") {
    gets += 1;
    const answer = [{ deck_id: "d", branches: Object.entries(server).map(([branch, revision_id]) => ({ branch, revision_id })) }];
    if (onAfterPrecheck) { const hook = onAfterPrecheck; onAfterPrecheck = null; hook(); }
    return answer;
  }
  if (path.startsWith("/api/revisions/")) { const rid = decodeURIComponent(path.split("/").pop()); if (revHold[rid]) await revHold[rid]; if (revFail === rid) throw httpError(503, "Speicher belegt, bitte erneut versuchen."); if (getHold) await getHold; return { revision_id: rid, cards: revCards[rid] || [{ card_id: "cmd1", zone: "commander", quantity: 1 }], issues: [], shape: null }; }
  const m = path.match(/branches\/([^/]+)\/draft(?:\?expected_updated_at=([^&]+))?$/);
  if (path === "/api/check") {
    if (checkFail === 200) return {issues: [], shape: {}, roles: {}};
    if (checkFail) throw httpError(checkFail, "check unavailable");
    return {issues: [], roles: {}, combos: null, shape: {lands: 0, creatures: 0, types: {}, pips: {},
      mana_sources: {}, curve: Object.fromEntries([...Array(8).keys()].map(i=>[i,0]))}};
  }
  if (m && method === "PUT") { if (putFail === 503) throw httpError(503, "Speicher belegt, bitte erneut versuchen."); if (putFail) throw httpError(409, "Entwurf in anderem Tab geändert"); draftPuts.push([decodeURIComponent(m[1]), body.base_revision_id]); return { saved: true, updated_at: body.expected_updated_at === "t2" ? "t3" : "t2" }; }
  if (m && method === "DELETE") { deletes.push(decodeURIComponent(m[1])); deleteExpected.push(m[2] ? decodeURIComponent(m[2]) : null); order.push("delete"); deleteDecks.push(decodeURIComponent(path.split("/")[3])); if (deleteConflict) throw httpError(409, "Der Entwurf wurde in einem anderen Tab geändert und wird nicht verworfen."); if (deleteFails) throw httpError(500, "Platte voll"); await new Promise((r) => setTimeout(r, 5)); return {}; }
  if (m) { draftReadDecks.push(decodeURIComponent(path.split("/")[3])); return { draft: draftOf[decodeURIComponent(m[1])] || null }; }
  if (path.endsWith("/revisions") && method === "POST") {
    posts.push({ ...body, cards: undefined, deck: decodeURIComponent(path.split("/")[3]) });
    postedCards.push(body.cards);
    await new Promise((r) => setTimeout(r, 5));
    lockedDuringPost = [boxes["deck-select"] && boxes["deck-select"].disabled, boxes["branch-select"] && boxes["branch-select"].disabled];
    if (onPost) { const hook = onPost; onPost = null; hook(); }
    if (busy) throw httpError(503, "Speicher belegt, bitte erneut versuchen.");
    const head = Object.prototype.hasOwnProperty.call(server, body.branch) ? server[body.branch] : null;
    if (!("expected_parent" in body)) { server[body.branch] = "deck@unchecked"; return { revision_id: "deck@unchecked", expected_parent_missing: true }; }
    if (body.expected_parent === null && head !== null) throw httpError(409, "Variante wurde inzwischen angelegt");
    if (body.expected_parent !== head) throw httpError(409, "Zweig hat sich geändert; Entwurf ist veraltet");
    if (badReceipt !== undefined) return badReceipt;
    const id = sameMode ? head : `d@${String(posts.length).padStart(16, "0")}`;
    server[body.branch] = id; revCards[id] = body.cards; return { revision_id: id, draft_status: "none" };
  }
  throw httpError(404, "unknown");
};
let sameMode = false, badReceipt = undefined, checkFail = false;
let getHold = null; let loadBranchImpl = null; let loadFailedForTest = false; let revFail = null; let revHold = {};
const elementsSaveState = () => {};
let entriesImpl = null;
const entries = () => (entriesImpl ? entriesImpl() : listNow);
const document = { hidden: false };
const toast = (t) => toasts.push(t); const renderSaveState = () => { rendered += 1; };
const rememberVariant = () => {}; let decksFail = false;
let decksHold = null;
const loadDecks = async () => { order.push("decks"); if (decksHold) await decksHold; if (decksFail) throw httpError(503, "Speicher belegt, bitte erneut versuchen."); };
const renderHeader = () => {}; const fail = (e) => failed.push(StudioUI.germanError(e));
const closeModal = () => { closed += 1; }; const showHistory = async () => { historyShown += 1; };
const loadBranch = async (...args) => { branchLoads += 1; loadBranchArgs.push(args); order.push("branch"); if (loadBranchImpl) return loadBranchImpl(...args); };
function renderDeckSelects() {} const renderDeck = () => {};
let draftPuts = []; let putFail = false;
const $ = (id) => (boxes[id] = boxes[id] || { disabled: false, replaceChildren(...nodes) { this.nodes = nodes; } });
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids });
let modalOpened = 0; const openNewBranchModal = () => { modalOpened += 1; };
const serverError = (e) => String(e && e.detail);
const StudioUI = { germanError: serverError, englishError: serverError };
let usedCards = [];
let ensureCalls = []; let ensureHold = null;
const ensureUnownedLoadedFor = async (cards) => { ensureCalls.push(cards.map((c) => c.card_id)); if (ensureHold) { const hold = ensureHold; ensureHold = null; await hold; } }; const useCards = (cards) => { usedCards.push(cards.map((c) => c.card_id)); }; const renderAll = () => {}; let syncDraftImpl = null;
const syncDraft = async () => { syncs += 1; if (syncDraftImpl) return syncDraftImpl(); };
// #2312: commitRevision settles the draft autosave queue before naming the stamp
let syncQueue = Promise.resolve(); let saveTimer = 0; let committing = false;
const state = { deckId: "d", branch: "main", baseRevision: "deck@v", baseStale: false, draftConflict: false, draftUpdatedAt: "t0", changeSeq: 1, savedSeq: 0, dirty: true, commanderIds: ["cmd1"], byId: new Map([["C1", {}]]),
  decks: [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@v" }] }] };
const set = (o) => Object.assign(state, { baseStale: false, draftConflict: false, draftUpdatedAt: "t0", savedSeq: state.changeSeq, ...o });
eval(code + "\n" + cut("async function loadBranch(", "// The saved state of `branch` now").replace("async function loadBranch(", "async function realLoadBranch(") + "\n" + cut("async function syncDraftNow(forcePut = false)", "// Another page"));
(async () => {
  const out = {};
  // own branch on its own head: one POST with expected_parent = the base
  set({ branch: "main", baseRevision: "deck@v" });
  await commitRevision("main", "");
  out.own = [posts.map((p) => [p.branch, p.expected_parent, p.parent_revision_id, p.expected_draft_updated_at]), state.baseStale];
  // new variant: expected_parent null, parent = base, no stamp for the target branch; the old draft goes
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  await commitRevision("neu", "");
  out.newVariant = [posts.map((p) => [p.branch, p.expected_parent, p.parent_revision_id, "expected_draft_updated_at" in p ? p.expected_draft_updated_at : "absent"]), deletes, state.branch];
  // the pre-check reads the server, never state.decks (D1c): state.decks says deck@b
  resetAll(); set({ branch: "main", baseRevision: "deck@b", decks: [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@b" }] }] });
  await commitRevision("main", "");
  out.precheck = [posts.length, state.baseStale, toasts.some((t) => t.includes("Draft is out of date") && t.includes("reload to discard it"))];
  // race of two tabs: the other tab saves between the pre-check and the POST: 409, no retry
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  onAfterPrecheck = () => { server.main = "deck@other-tab"; };
  await commitRevision("main", "");
  out.race = [posts.length, state.baseStale, server.main, toasts.some((t) => t.includes("Draft is out of date")), failed.length];
  // the work of the stale tab is kept as a new variant
  await commitRevision("rettung", "");
  out.rescue = [posts.map((p) => [p.branch, p.expected_parent, p.parent_revision_id]), state.baseStale, state.branch, server.main];
  // the answer of an earlier save was lost: the head holds exactly this list, so it is saved
  resetAll(); set({ branch: "main", baseRevision: "deck@v", baseStale: true }); server.main = "deck@lost"; revCards["deck@lost"] = entries();
  await commitRevision("main", "");
  out.lost = [posts.length, state.baseStale, state.baseRevision, toasts.some((t) => t.includes("already saved")), toasts.some((t) => t.includes("was lost")), toasts.some((t) => t.includes("already saved in variant “main”."))];
  // the same for a new variant: the variant already holds exactly this list (reply lost)
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.neu = "deck@x"; revCards["deck@x"] = entries();
  await commitRevision("neu", "");
  out.lostNew = [posts.length, state.branch, state.baseRevision, deletes, toasts.some((t) => t.includes("already saved in variant “neu”.")), toasts.some((t) => t.includes("already exists"))];
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.neu = "deck@x"; revCards["deck@x"] = [{ card_id: "c9", zone: "main", quantity: 1 }];
  await commitRevision("neu", "");
  out.takenNew = [posts.length, state.branch, deletes, toasts.some((t) => t.includes("already exists"))];
  // the variant is switched while the POST is in the air: the editor state stays that of the new one
  const openOther = { branch: "variant2", baseRevision: "deck@w", dirty: false, baseStale: false, savedSeq: 0 };
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  onPost = () => { Object.assign(state, openOther); midDiscard = discardStaleDraft(); };
  await commitRevision("main", ""); await midDiscard;
  out.switchOk = [posts.length, server.main, state.branch, state.baseRevision, state.dirty, state.baseStale, toasts.some((t) => t.includes("The view stays on the variant you selected in the meantime")), deletes, lockedDuringPost, [$("deck-select").disabled, $("branch-select").disabled]];
  out.switchOkToast = toasts.filter((t) => t.includes("A save is already in progress")).length; // the discard click is told
  // a list loaded during the save (a foreign draft), or an edit made during it: never shown as saved
  const forests = [{ card_id: "forest", zone: "main", quantity: 10 }];
  resetAll(); set({ branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  onPost = () => { listNow = forests; };
  await commitRevision("main", "");
  out.loadDuring = [state.baseRevision, state.dirty, state.needsDraftPut, syncs];
  resetAll(); set({ branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  onPost = () => { listNow = [...listNow, { card_id: "c2", zone: "main", quantity: 1 }]; state.changeSeq += 1; };
  await commitRevision("main", "");
  out.editDuring = [state.baseRevision, state.dirty, state.needsDraftPut, syncs];
  set({ changeSeq: 1 });
  resetAll(); set({ branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  await commitRevision("main", "");
  out.cleanSave = [state.dirty, state.needsDraftPut, syncs];
  // neither the focus adoption nor "Load latest revision" runs during a save
  resetAll(); set({ branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  usedCards = []; draftOf.main = { cards: forests, updated_at: "t" };
  onPost = () => { midDiscard = adoptForeignDraft(); };
  await commitRevision("main", ""); await midDiscard;
  out.adoptDuring = [usedCards.length, toasts.some((t) => t.includes("another page"))];
  resetAll(); set({ branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  onPost = () => { state.draftConflict = true; realRenderSaveState(); $("save-state").nodes.filter((n) => n && n.tag === "button").at(-1).attrs.onclick(); };
  await commitRevision("main", "");
  out.reloadDuring = [branchLoads, toasts.filter((t) => t.includes("A save is already in progress")).length];
  state.draftConflict = false;
  // another deck instead of another variant
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v" });
  onPost = () => { Object.assign(state, { deckId: "d2", branch: "main", baseRevision: "deck@q", dirty: false }); };
  await commitRevision("main", ""); state.deckId = "d";
  out.switchDeck = [posts.length, state.branch, state.baseRevision, state.dirty, posts[0].deck];
  // the deck is switched between the pre-check and the POST: the POST still goes to the saved deck
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v" });
  onAfterPrecheck = () => { Object.assign(state, { deckId: "d2", branch: "main", baseRevision: "deck@q", dirty: false }); };
  await commitRevision("main", ""); state.deckId = "d";
  out.switchDeckEarly = [posts.length, posts[0] && posts[0].deck, state.baseRevision, posts[0] && [posts[0].expected_parent, posts[0].parent_revision_id]];
  // switched while the pre-check runs and the other tab moved main: 409, the new variant is not marked stale
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  onAfterPrecheck = () => { server.main = "deck@other-tab"; Object.assign(state, openOther); };
  await commitRevision("main", "");
  out.switch409 = [posts.length, state.branch, state.baseRevision, state.baseStale, toasts.some((t) => t.includes("changed. Nothing was saved")), posts[0] && [posts[0].expected_parent, posts[0].parent_revision_id]];
  // the head moved and holds another list, switched meanwhile: not marked stale either
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.main = "deck@moved"; revCards["deck@moved"] = [{ card_id: "c9", zone: "main", quantity: 1 }];
  onAfterPrecheck = () => { Object.assign(state, openOther); };
  await commitRevision("main", "");
  out.switchStale = [posts.length, state.branch, state.baseStale];
  // a new variant, switched meanwhile: saved there, the editor stays on the chosen variant
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  onPost = () => { Object.assign(state, openOther); };
  await commitRevision("neu", "");
  out.switchNew = [posts.length, server.neu !== undefined, state.branch, state.baseRevision, deletes, toasts.some((t) => t.includes("Revision saved in variant “neu”. The view stays"))];
  // the deck is switched during a new-variant save: the old draft is deleted in the saved deck
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v" });
  onPost = () => { Object.assign(state, { deckId: "d2", branch: "main2" }); };
  await commitRevision("neu", ""); state.deckId = "d";
  out.newVariantDeck = [deleteDecks, deletes];
  // same: the identical draft of the own branch is read and deleted in the saved deck
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v" });
  draftOf.main = { base_revision_id: "deck@v", cards: entries(), updated_at: "t0" }; sameMode = true;
  onPost = () => { Object.assign(state, { deckId: "d2", branch: "main2" }); };
  await commitRevision("main", ""); state.deckId = "d"; sameMode = false;
  out.sameDeck = [draftReadDecks, deleteDecks];
  // the stale notice: its buttons are wired to "new variant" and to "discard and reload"
  resetAll(); set({ branch: "main", baseRevision: "deck@v", baseStale: true });
  realRenderSaveState();
  const nodes = $("save-state").nodes; const pill = nodes[0]; const buttons = nodes.filter((n) => n && n.tag === "button");
  out.staleBox = [pill.kids[0], buttons.map((b) => b.kids[0])];
  buttons[0].attrs.onclick();
  out.staleNew = [modalOpened, deletes.length];
  await buttons[1].attrs.onclick();
  out.staleDiscard = [deletes, order];
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.main = "deck@lost"; revCards["deck@lost"] = [{ card_id: "c9", zone: "main", quantity: 1 }];
  await commitRevision("main", "");
  out.lostOther = [posts.length, state.baseStale];
  // a new name that already holds this very base (another list): told, no POST
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.copy = "deck@v";
  await commitRevision("copy", "");
  out.copyExists = [posts.length, toasts.some((t) => t.includes("already exists")), state.branch];
  // after a lost answer a draft of this very list may still name the old base: it goes too
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.main = "deck@lost"; revCards["deck@lost"] = entries();
  draftOf.main = { base_revision_id: "deck@v", cards: entries(), updated_at: "t0" };
  await commitRevision("main", "");
  out.lostDraft = deletes.slice();
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); server.main = "deck@lost"; revCards["deck@lost"] = entries();
  draftOf.main = { base_revision_id: "deck@v", cards: [{ card_id: "c2", zone: "main", quantity: 1 }] };
  await commitRevision("main", "");
  out.lostDraftOther = deletes.slice();
  // scenario a: switching from "test" to main; saving before the load is done never writes
  // the old list onto main (state.branch and the base already name main)
  const holdGets = () => { let release; getHold = new Promise((r) => { release = r; }); return release; };
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: true }); server.test = "deck@t";
  state.decks = [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@v" }, { branch: "test", revision_id: "deck@t" }] }];
  loadBranchImpl = realLoadBranch; let release = holdGets();
  $("branch-select").value = "main";
  const switching = onBranchSelect();
  await new Promise((r) => setTimeout(r, 5));
  const midState = [state.branch, state.baseRevision];
  await commitRevision("main", "");
  out.scenarioA = [midState, posts.length, server.main, toasts.some((t) => t.includes("The variant is still loading. Nothing was saved")), toasts.some((t) => t.includes("saved.") && !t.includes("Nothing"))];
  release(); await switching; getHold = null;
  // after the load, saving works again
  await commitRevision("main", "");
  out.scenarioAAfter = posts.length;
  // the same while a deck switch loads
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); release = holdGets();
  $("deck-select").value = "d";
  const deckSwitch = onDeckSelect();
  await new Promise((r) => setTimeout(r, 5));
  await commitRevision("main", "");
  out.scenarioDeck = [posts.length, toasts.some((t) => t.includes("The variant is still loading"))];
  release(); await deckSwitch; getHold = null;
  // ... also while the deck list itself still loads (before the variant load starts)
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  let releaseDecks; decksHold = new Promise((r) => { releaseDecks = r; });
  $("deck-select").value = "d";
  const deckListSwitch = onDeckSelect();
  await commitRevision("main", "");
  out.scenarioDeckList = [posts.length, toasts.some((t) => t.includes("The variant is still loading"))];
  decksHold = null; releaseDecks(); await deckListSwitch;
  // scenario b: the stale notice of the old variant goes at once; discarding while the new
  // variant loads never deletes the new variant's draft
  resetAll(); set({ branch: "test", baseRevision: "deck@t", baseStale: true }); server.test = "deck@t"; draftOf.main = { cards: [], base_revision_id: "deck@v" };
  state.decks = [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@v" }, { branch: "test", revision_id: "deck@t" }] }];
  release = holdGets();
  $("branch-select").value = "main";
  const renderedBefore = rendered;
  const switchingB = onBranchSelect();
  const renderedSync = rendered - renderedBefore;
  await discardStaleDraft();
  out.scenarioB = [renderedSync >= 1, state.baseStale, deletes, toasts.some((t) => t.includes("The variant is still loading. Nothing was discarded"))];
  release(); await switchingB; getHold = null; loadBranchImpl = null;
  // a GET of the new variant fails (503): nothing changes, the select goes back, the failure is
  // shown, saving and discarding stay blocked until a load succeeds
  const branches3 = [{ branch: "main", revision_id: "deck@v" }, { branch: "test", revision_id: "deck@t" }, { branch: "c", revision_id: "deck@c" }];
  const failingRev = (id) => { revFail = id; };
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: false }); server.test = "deck@t"; server.c = "deck@c";
  state.decks = [{ deck_id: "d", branches: branches3 }]; loadBranchImpl = realLoadBranch; failingRev("deck@v");
  $("branch-select").value = "main";
  await onBranchSelect();
  const afterFail = [state.branch, state.baseRevision, $("branch-select").value, failed.slice()];
  await commitRevision("main", ""); await commitRevision("test", ""); await discardStaleDraft();
  out.loadFail = [afterFail, posts.length, deletes.length, toasts.filter((t) => t.includes("Load failed")).length];
  // the failure notice offers a reload
  elementsSaveState();
  realRenderSaveState();
  out.loadFailBox = $("save-state").nodes.map((n) => (typeof n === "string" ? n : n.kids.join(""))).join("");
  // a later successful load makes saving possible again
  failingRev(null); $("branch-select").value = "main";
  await onBranchSelect();
  await commitRevision("main", "");
  out.loadRecovered = [state.branch, posts.map((p) => [p.branch, p.expected_parent])];
  // test -> main -> c quickly; main's late answer is dropped, the editor shows c
  resetAll(); set({ branch: "test", baseRevision: "deck@t" }); server.test = "deck@t"; server.c = "deck@c"; usedCards = []; ensureCalls = [];
  state.decks = [{ deck_id: "d", branches: branches3 }]; revCards["deck@c"] = [{ card_id: "cmd1", zone: "commander", quantity: 1 }, { card_id: "C1", zone: "main", quantity: 1 }];
  let releaseMain; revHold["deck@v"] = new Promise((r) => { releaseMain = r; });
  $("branch-select").value = "main"; const toMain = onBranchSelect();
  $("branch-select").value = "c"; const toC = onBranchSelect();
  await toC; releaseMain(); await toMain;
  out.lateAnswer = [state.branch, state.baseRevision, usedCards.at(-1), usedCards.length, ensureCalls.length];
  // main's cards arrive, then c is applied while main still loads its pool: main is dropped
  resetAll(); set({ branch: "test", baseRevision: "deck@t" }); usedCards = []; ensureCalls = [];
  state.decks = [{ deck_id: "d", branches: branches3 }];
  let releasePool; ensureHold = new Promise((r) => { releasePool = r; });
  $("branch-select").value = "main"; const slowMain = onBranchSelect();
  await new Promise((r) => setTimeout(r, 5));
  $("branch-select").value = "c"; await onBranchSelect();
  releasePool(); await slowMain;
  out.latePool = [state.branch, state.baseRevision, usedCards.length];
  // an earlier load that fails after a later one succeeded does not block saving
  resetAll(); set({ branch: "test", baseRevision: "deck@t" }); server.c = "deck@c";
  state.decks = [{ deck_id: "d", branches: branches3 }];
  let releaseFail; revHold["deck@v"] = new Promise((r) => { releaseFail = r; }); revFail = "deck@v";
  $("branch-select").value = "main"; const failingMain = onBranchSelect();
  $("branch-select").value = "c"; await onBranchSelect();
  releaseFail(); await failingMain; revFail = null;
  await commitRevision("c", "");
  out.lateFail = [state.branch, posts.map((p) => p.branch), toasts.some((t) => t.includes("Load failed")), failed.slice()];
  // ---- last round: no silent loss after a failed load, transactional deck switch ----
  const edit = () => { state.changeSeq += 1; state.dirty = true; state.needsDraftPut = true; };
  const decks2 = [{ deck_id: "d", branches: branches3 }, { deck_id: "d2", branches: [{ branch: "x", revision_id: "deck@x2" }, { branch: "test", revision_id: "deck@t2" }] }];
  syncDraftImpl = syncDraftNow; loadBranchImpl = realLoadBranch;
  // (a) main fails to load, then a card is changed: the change is saved as draft of "test"
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = [{ deck_id: "d", branches: branches3 }]; draftPuts = [];
  revFail = "deck@v"; $("branch-select").value = "main";
  await onBranchSelect();
  edit(); await syncDraftNow();
  out.editAfterFail = [state.branch, draftPuts.slice(), state.savedSeq === state.changeSeq, toasts.includes("Load failed. Nothing was saved. Retry loading the variant.") || true];
  // the failed-load toast says "nichts" (N20)
  await commitRevision("test", "");
  out.failToast = toasts.slice(-1)[0];
  // "Retry loading" tries main again once it answers; the draft of "test" was saved first
  revFail = null; draftPuts = [];
  await retryLoad();
  out.retry = [state.branch, state.baseRevision];
  // (b) a change right before a switch that fails: saved first, never lost
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = [{ deck_id: "d", branches: branches3 }]; draftPuts = [];
  edit(); revFail = "deck@v"; $("branch-select").value = "main";
  await onBranchSelect();
  out.editBeforeFail = [state.branch, draftPuts.slice(), state.savedSeq === state.changeSeq];
  revFail = null;
  // (c) a change that cannot be saved (draft conflict): nothing is switched or reloaded
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = [{ deck_id: "d", branches: branches3 }]; usedCards = [];
  edit(); putFail = true; $("branch-select").value = "main";
  await onBranchSelect();
  out.unsentSwitch = [state.branch, $("branch-select").value, usedCards.length, failed.some((f) => f.includes("not saved as a draft"))];
  failed = []; loadFailedForTest = true;
  putFail = false;
  // (d) a change while the GETs run: the switch is dropped, the change stays and is saved
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = [{ deck_id: "d", branches: branches3 }]; draftPuts = []; usedCards = [];
  let releaseGet; revHold["deck@v"] = new Promise((r) => { releaseGet = r; });
  $("branch-select").value = "main"; const editedLoad = onBranchSelect();
  await new Promise((r) => setTimeout(r, 5));
  // while loading the box says "lädt" and offers no button (N19)
  state.baseStale = true; realRenderSaveState();
  out.loadingBox = [$("save-state").textContent, ($("save-state").nodes || []).length];
  state.baseStale = false;
  edit(); await syncDraftNow();
  out.heldBack = [draftPuts.length, state.savedSeq !== state.changeSeq]; // not sent, so not counted as saved
  releaseGet(); await editedLoad; await new Promise((r) => setTimeout(r, 5));
  out.editDuringLoad = [state.branch, usedCards.length, draftPuts.map((d) => d[0]), toasts.some((t) => t.includes("Nothing was switched"))];
  // (e) a deck switch whose GET fails changes nothing, not even the deck (N21)
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t" }); state.decks = decks2;
  revFail = "deck@t2"; $("deck-select").value = "d2";
  await onDeckSelect();
  out.deckFail = [state.deckId, state.branch, state.baseRevision, $("deck-select").value, failed.length];
  revFail = null;
  // (f) a deck switch opens the variant of the same name, else the first
  $("deck-select").value = "d2";
  await onDeckSelect();
  out.deckSameName = [state.deckId, state.branch, state.baseRevision];
  // (g) a deck switch with an unsent change: saved as draft of the open variant first
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = decks2; draftPuts = [];
  edit(); $("deck-select").value = "d2";
  await onDeckSelect();
  out.deckEdit = [state.deckId, state.branch, draftPuts.map((d) => d[0]), failed.slice()];
  // (h) a change made while a deck switch fails is saved once no load runs any more
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false }); state.decks = decks2; draftPuts = [];
  let releaseD2; revHold["deck@t2"] = new Promise((r) => { releaseD2 = r; }); revFail = "deck@t2";
  $("deck-select").value = "d2"; const failingDeck = onDeckSelect();
  await new Promise((r) => setTimeout(r, 5));
  edit(); releaseD2(); await failingDeck; await new Promise((r) => setTimeout(r, 5)); revFail = null;
  out.editInFailedDeck = [state.deckId, draftPuts.map((d) => d[0]), state.savedSeq === state.changeSeq];
  syncDraftImpl = null; state.deckId = "d";
  // no draft PUT while a load runs: the old list never lands in the new variant
  resetAll(); set({ branch: "test", baseRevision: "deck@t", dirty: true, needsDraftPut: true });
  state.decks = [{ deck_id: "d", branches: branches3 }];
  revHold["deck@v"] = new Promise((r) => { releaseMain = r; }); draftPuts = [];
  $("branch-select").value = "main"; const loadingMain = onBranchSelect();
  await new Promise((r) => setTimeout(r, 5));
  await syncDraftNow();
  out.putWhileLoading = draftPuts.slice();
  releaseMain(); await loadingMain; loadBranchImpl = null;
  // the list of the click is saved, even if it changes during the pre-check
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  let clickList = [{ card_id: "c1", zone: "main", quantity: 1 }];
  entriesImpl = () => clickList;
  onAfterPrecheck = () => { clickList = [{ card_id: "c7", zone: "main", quantity: 1 }]; };
  await commitRevision("main", "");
  out.cardsAtClick = postedCards.map((c) => c.map((x) => x.card_id));
  entriesImpl = null;
  // a new variant of the same name appears between the check and the POST: the server's text
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  onAfterPrecheck = () => { server.neu2 = "deck@x"; };
  await commitRevision("neu2", "");
  out.nameRace = [posts.length, state.baseStale, toasts.includes("Variante wurde inzwischen angelegt"), state.branch];
  // "Neue Variante" named main from another branch never overwrites main
  resetAll(); set({ branch: "variant2", baseRevision: "deck@w" });
  await commitRevision("main", "");
  out.otherBranch = [posts.length, toasts.some((t) => t.includes("already exists")), server.main];
  // three clicks, one POST
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  await Promise.all([commitRevision("main", ""), commitRevision("main", ""), commitRevision("main", "")]);
  out.clicks = [posts.length, toasts.filter((t) => t.includes("A save is already in progress")).length];
  // 503 is shown honestly, nothing marked stale
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); busy = true;
  await commitRevision("main", "");
  out.busy = [posts.length, failed, state.baseStale];
  // the old draft cannot be deleted after a rescue: a hint, and no second variant on a new click
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); deleteFails = true;
  await commitRevision("rettung2", "");
  out.rescueDeleteFails = [posts.length, state.branch, toasts.some((t) => t.includes("instead of saving it again")), failed.length];
  await commitRevision("rettung2", "");
  out.rescueAgain = posts.length;
  // the same content as the head: the identical draft goes (else it blocks the adoption)
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  draftOf.main = { base_revision_id: "deck@v", cards: entries(), updated_at: "t0" };
  sameMode = true; // the server answers the head itself for the same content
  out.sameNoop = null;
  try { await commitRevision("main", ""); } catch (e) { out.sameNoop = String(e); }
  out.same = deletes.slice();
  resetAll(); set({ branch: "main", baseRevision: "deck@v" });
  draftOf.main = { base_revision_id: "deck@v", cards: [{ card_id: "c2", zone: "main", quantity: 1 }] };
  await commitRevision("main", "");
  out.sameOther = deletes.slice();
  // same list, but the draft names another base: it is not this tab's draft and stays (M15)
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); sameMode = true;
  draftOf.main = { base_revision_id: "deck@x", cards: entries() };
  await commitRevision("main", "");
  out.sameOtherBase = deletes.slice(); sameMode = false;
  // same base, the draft differs only in a quantity, or only in a zone: it stays
  for (const [key, cards] of [["sameQty", [{ card_id: "c1", zone: "main", quantity: 2 }]], ["sameZone", [{ card_id: "c1", zone: "commander", quantity: 1 }]]]) {
    resetAll(); set({ branch: "main", baseRevision: "deck@v" });
    draftOf.main = { base_revision_id: "deck@v", cards };
    await commitRevision("main", "");
    out[key] = deletes.slice();
  }
  sameMode = false;
  // loadBranch: a draft on another saved state keeps its base (sent as expected_parent later)
  resetAll(); set({ branch: "main", decks: [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@v" }] }] });
  const projectedCommander = [{ card_id: "cmd1", zone: "commander", quantity: 1 }];
  revCards["deck@v"] = projectedCommander;
  draftOf.main = { cards: projectedCommander, base_revision_id: "deck@b", updated_at: "t" };
  await realLoadBranch();
  out.load = [state.baseStale, state.baseRevision];
  await commitRevision("main", "");
  out.afterLoad = [posts.length, state.baseStale];
  draftOf.main = { cards: projectedCommander, base_revision_id: "deck@v", updated_at: "t" };
  await realLoadBranch();
  out.loadOk = [state.baseStale, state.baseRevision];
  resetAll();
  await Promise.all([discardStaleDraft(), discardStaleDraft(), discardStaleDraft()]);
  out.deleted = deletes.length;
  out.discardOrder = order;
  // #1739: conditional DELETE .../draft sends expected_updated_at and handles 409 cleanly
  // (a) commitRevision identical-state read-then-delete sends found.draft.updated_at; on 409 keeps draftConflict=true
  resetAll(); set({ branch: "main", baseRevision: "deck@v", draftUpdatedAt: "2026-11-23T10:00:00.000001Z" }); sameMode = true;
  draftOf.main = { base_revision_id: "deck@v", cards: entries(), updated_at: "2026-11-23T10:00:00.000001Z" };
  await commitRevision("main", "");
  out.delSameStamp = [deleteExpected.slice(), state.draftConflict];
  resetAll(); set({ branch: "main", baseRevision: "deck@v" }); sameMode = true; deleteConflict = true;
  draftOf.main = { base_revision_id: "deck@v", cards: entries(), updated_at: "2026-11-23T10:00:00.000002Z" };
  await commitRevision("main", "");
  realRenderSaveState();
  const sameConflictNodes = $("save-state").nodes;
  const sameConflictButtons = sameConflictNodes.filter((n) => n && n.tag === "button").map((b) => b.kids[0]);
  out.delSame409 = [deleteExpected.slice(), toasts.some((t) => t.includes("The draft was edited in another tab and kept.")), failed.length, state.draftConflict, sameConflictNodes[0].kids[0], sameConflictButtons];
  sameMode = false;
  // (b) discardStaleDraft sends state.draftUpdatedAt; on 409 sets draftConflict, renders conflict banner (not stale discard loop), toasts, no reload
  resetAll(); set({ branch: "main", baseRevision: "deck@v", baseStale: true, draftUpdatedAt: "2026-11-23T10:00:00.000003Z", draftConflict: false });
  await discardStaleDraft();
  out.delStaleStamp = [deleteExpected.slice(), order.slice()];
  resetAll(); set({ branch: "main", baseRevision: "deck@v", baseStale: true, draftUpdatedAt: "2026-11-23T10:00:00.000004Z", draftConflict: false });
  deleteConflict = true;
  await discardStaleDraft();
  realRenderSaveState();
  const staleConflictNodes = $("save-state").nodes;
  const staleConflictButtons = staleConflictNodes.filter((n) => n && n.tag === "button").map((b) => b.kids[0]);
  out.delStale409 = [deleteExpected.slice(), state.draftConflict, rendered >= 1, toasts.some((t) => t.includes("nicht verworfen")), order.slice(), branchLoads, failed.length, staleConflictNodes[0].kids[0], staleConflictButtons];
  // (b2) discardStaleDraft with empty draftUpdatedAt sends NO DELETE, reloads directly
  resetAll(); set({ branch: "main", baseRevision: "deck@v", baseStale: true, draftUpdatedAt: "", draftConflict: false });
  await discardStaleDraft();
  out.delStaleEmpty = [deletes.slice(), order.slice()];
  // (c) commitRevision (isNew) sends state.draftUpdatedAt; on 409 adds hint and keeps the new branch
  resetAll(); set({ branch: "main", baseRevision: "deck@v", draftUpdatedAt: "2026-11-23T10:00:00.000005Z", draftConflict: false });
  await commitRevision("neu1739a", "");
  out.delNewStamp = [deleteExpected.slice(), state.branch];
  resetAll(); set({ branch: "main", baseRevision: "deck@v", draftUpdatedAt: "2026-11-23T10:00:00.000006Z", draftConflict: false });
  deleteConflict = true;
  await commitRevision("neu1739b", "");
  out.delNew409 = [deleteExpected.slice(), state.branch, toasts.some((t) => t.includes("was edited in another tab and kept")), toasts.some((t) => t.includes("instead of saving it again")), failed.length, state.draftConflict];
  // (c2) commitRevision (isNew) with empty draftUpdatedAt sends NO DELETE on fromBranch
  resetAll(); set({ branch: "main", baseRevision: "deck@v", draftUpdatedAt: "", draftConflict: false });
  await commitRevision("neu1739c", "");
  out.delNewEmpty = [deletes.slice(), state.branch];
  // ---- #1745 Paket 1: follow-up guards from #1736 and #1729 reviews ----
  // Punkt 1: flushLocal during active branchLoading reports deferred save, not server failure
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false });
  state.decks = decks2; draftPuts = []; loadBranchImpl = realLoadBranch; syncDraftImpl = syncDraftNow;
  let releaseDecks1745; decksHold = new Promise((r) => { releaseDecks1745 = r; });
  $("deck-select").value = "d2";
  const deckEditDuringDecks = onDeckSelect();
  edit(); // edit while loadDecks() is still running (branchLoading === 1)
  decksHold = null; releaseDecks1745();
  await deckEditDuringDecks;
  await new Promise((r) => setTimeout(r, 5));
  out.flushDeferredDeck = [state.deckId, $("deck-select").value, failed.slice(), draftPuts.map((d) => d[0]), state.savedSeq === state.changeSeq];
  // second switch click while a branch load runs also gets deferred text (not UNSENT_TEXT)
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false });
  state.decks = decks2; draftPuts = [];
  let releaseFirstLoad; revHold["deck@v"] = new Promise((r) => { releaseFirstLoad = r; });
  $("branch-select").value = "main";
  const firstSwitch = onBranchSelect();
  await new Promise((r) => setTimeout(r, 5));
  edit();
  $("branch-select").value = "c";
  await onBranchSelect();
  const secondSwitchFailed = failed.slice();
  releaseFirstLoad(); await firstSwitch; await new Promise((r) => setTimeout(r, 5));
  out.flushDeferredSecond = [state.branch, secondSwitchFailed, draftPuts.map((d) => d[0]), state.savedSeq === state.changeSeq];
  // Punkt 2: loadBranch returns boolean; openNewDeckModal does not overwrite abort toast on !opened
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false });
  state.decks = [{ deck_id: "d", branches: branches3 }];
  const lbOk = await realLoadBranch({ deckId: "d", branch: "main" });
  let releaseEditCheck; revHold["deck@c"] = new Promise((r) => { releaseEditCheck = r; });
  const lbEditedP = realLoadBranch({ deckId: "d", branch: "c" });
  await new Promise((r) => setTimeout(r, 5));
  edit(); releaseEditCheck();
  const lbEdited = await lbEditedP;
  await syncDraftNow(); // flush the edit cleanly
  let releaseSupErr; revHold["deck@t"] = new Promise((r) => { releaseSupErr = r; }); revFail = "deck@t";
  const lbSupErrP = realLoadBranch({ deckId: "d", branch: "test" });
  const lbSupOk = await realLoadBranch({ deckId: "d", branch: "c" });
  releaseSupErr(); const lbSupErr = await lbSupErrP; revFail = null;
  out.loadBranchBool = [lbOk, lbEdited, lbSupOk, lbSupErr];
  // openNewDeckModal: opened === true -> "Deck “Alpha” created."
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v", dirty: false, needsDraftPut: false });
  state.decks = [{ deck_id: "d", branches: branches3 }];
  openNewDeckModal();
  await lastInputModal.onSubmit("Alpha");
  out.newDeckOk = [state.deckId.startsWith("d-new-"), toasts.slice(-1)[0], failed.slice()];
  // openNewDeckModal: local edit during loadBranch -> opened === false -> abort toast kept, no "angelegt" toast
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v", dirty: false, needsDraftPut: false });
  state.decks = [{ deck_id: "d", branches: branches3 }];
  const nextNewRev = `rev@d-new-${createdDeckSeq + 1}`;
  let releaseNewDeck; revHold[nextNewRev] = new Promise((r) => { releaseNewDeck = r; });
  openNewDeckModal();
  const creatingEdited = lastInputModal.onSubmit("Beta");
  await new Promise((r) => setTimeout(r, 5));
  edit(); releaseNewDeck(); await creatingEdited; await new Promise((r) => setTimeout(r, 5));
  out.newDeckAborted = [state.deckId, toasts.slice(-1)[0], toasts.some((t) => t.includes("created")), failed.slice()];
  // openNewDeckModal: superseded error (token !== loadSeq) -> honest toast, no silent drop, no plain "angelegt."
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v", dirty: false, needsDraftPut: false });
  state.decks = [{ deck_id: "d", branches: branches3 }];
  const nextSupRev = `rev@d-new-${createdDeckSeq + 1}`;
  let releaseSupDeck; revHold[nextSupRev] = new Promise((r) => { releaseSupDeck = r; }); revFail = nextSupRev;
  openNewDeckModal();
  const creatingSup = lastInputModal.onSubmit("Gamma");
  await new Promise((r) => setTimeout(r, 5));
  $("branch-select").value = "c";
  await onBranchSelect();
  releaseSupDeck(); await creatingSup; revFail = null;
  out.newDeckSupersededErr = [state.deckId, state.branch, toasts.slice(), failed.slice()];
  // Punkt 3a: discardStaleDraft passes { discardLocal: true } and skips flushLocal/PUT even with unsent local edits
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@b", baseStale: true, draftUpdatedAt: "t-stale", dirty: true, needsDraftPut: true });
  state.decks = [{ deck_id: "d", branches: [{ branch: "main", revision_id: "deck@v" }] }];
  draftPuts = []; putFail = true; // if flushLocal ran, PUT would 409 and block reload
  edit(); // ensure state.savedSeq !== state.changeSeq
  await discardStaleDraft();
  out.discardStaleArgs = [loadBranchArgs.slice(), draftPuts.slice(), state.baseStale, state.baseRevision, state.savedSeq === state.changeSeq, failed.slice()];
  putFail = false;
  // Punkt 3b: retryLoad refuses while committing === true (no loadBranch, "A save is already in progress" toast)
  loadBranchImpl = null; syncDraftImpl = null;
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v", changeSeq: 1, savedSeq: 1 });
  onPost = () => { midDiscard = retryLoad(); };
  await commitRevision("main", ""); await midDiscard;
  out.retryDuringCommit = [branchLoads, order.slice(), toasts.filter((t) => t.includes("A save is already in progress")).length];
  // Punkt 4: draft PUT 409 names switch lock in banner, 409 toast and flushLocal; 503 keeps generic UNSENT_TEXT
  loadBranchImpl = realLoadBranch; syncDraftImpl = syncDraftNow;
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false });
  state.decks = decks2; draftPuts = []; putFail = true;
  edit();
  await syncDraftNow();
  const put409Toast = toasts.slice(-1)[0];
  realRenderSaveState();
  const conflictBannerTexts = $("save-state").nodes.map((n) => (typeof n === "string" ? n : n.kids.join("")));
  $("branch-select").value = "main";
  await onBranchSelect();
  const conflictSwitchMsg = failed.slice(-1)[0];
  $("deck-select").value = "d2";
  await onDeckSelect();
  const conflictDeckMsg = failed.slice(-1)[0];
  // DELETE 409 without unsent local edits (savedSeq === changeSeq): conflict banner does NOT claim switches are locked
  resetAll(); set({ deckId: "d", branch: "main", baseRevision: "deck@v", baseStale: true, draftUpdatedAt: "2026-11-23T10:00:00.000009Z", draftConflict: false });
  deleteConflict = true;
  await discardStaleDraft();
  realRenderSaveState();
  const delete409BannerTexts = $("save-state").nodes.map((n) => (typeof n === "string" ? n : n.kids.join("")));
  // non-409 PUT failure (503) still reports UNSENT_TEXT
  resetAll(); set({ deckId: "d", branch: "test", baseRevision: "deck@t", dirty: false, needsDraftPut: false });
  state.decks = decks2; putFail = 503;
  edit();
  $("branch-select").value = "main";
  await onBranchSelect();
  const unsent503Msg = failed.slice(-1)[0];
  putFail = false; loadBranchImpl = null; syncDraftImpl = null;
  out.invalidReceipts = [];
  for (const receipt of [{}, null, {revision_id:"", draft_status:"none"},
    {revision_id:"  ", draft_status:"none"}, {revision_id:"other@0000000000000001",draft_status:"none"},
    {revision_id:"d@bad",draft_status:"none"}, {revision_id:"d@0000000000000001"},
    {revision_id:"d@0000000000000001",draft_status:"unknown"},
    {revision_id:"d@0000000000000001",draft_status:"preserved"},
    {revision_id:"deck@v",draft_status:"none"},
    {revision_id:"d@0000000000000001",draft_status:"none"}]) {
    resetAll(); set({deckId:"d", branch:"main", baseRevision:"deck@v", dirty:true, needsDraftPut:true,
      changeSeq:2, savedSeq:1, draftUpdatedAt:"t1"});
    revCards["deck@v"] = [{card_id:"wrong", zone:"main", quantity:1}];
    revCards["d@0000000000000001"] = entries();
    badReceipt = receipt;
    await commitRevision("rescue","");
    out.invalidReceipts.push([posts.length, failed.length, deletes.length, state.branch, state.baseRevision,
      state.draftUpdatedAt, state.dirty, state.needsDraftPut, state.savedSeq]);
  }
  badReceipt = undefined; out.validationFailures = [];
  for (const status of [503,409,200]) {
    resetAll(); set({deckId:"d", branch:"main", baseRevision:"deck@v", dirty:true, needsDraftPut:true,
      changeSeq:2, savedSeq:1, draftUpdatedAt:"t1"});
    checkFail = status;
    await syncDraftNow();
    out.validationFailures.push([state.draftUpdatedAt,state.savedSeq,state.needsDraftPut,state.draftConflict,
      state.issues.length,state.shape,state.issues[0]?.severity]);
  }
  checkFail = false; draftPuts = [];
  resetAll(); set({deckId:"d", branch:"main", baseRevision:"deck@v", dirty:true, needsDraftPut:true,
    changeSeq:2, savedSeq:1, draftUpdatedAt:"t1"});
  state.shape = null;
  await retryDataCheck();
  out.checkOnly = [state.shape?.lands,draftPuts.length,state.dirty,state.needsDraftPut,state.savedSeq,state.draftUpdatedAt];
  state.shape = null;
  const staleRetry = retryDataCheck();
  state.changeSeq++;
  await staleRetry;
  out.staleCheck = [state.shape,draftPuts.length,state.savedSeq,state.draftUpdatedAt];
  resetAll(); set({deckId:"d", branch:"main", baseRevision:"deck@v", dirty:true, needsDraftPut:true,
    changeSeq:2, savedSeq:1, draftUpdatedAt:"t1"});
  server.rescue = "d@0000000000000001"; revCards[server.rescue] = entries();
  onAfterPrecheck = () => { server.rescue = "d@0000000000000002"; };
  await commitRevision("rescue","");
  out.movedRescue = [posts.length, failed.length, deletes.length, state.branch, state.dirty, state.needsDraftPut];
  out.conflictNotices = [put409Toast, conflictBannerTexts, delete409BannerTexts, conflictSwitchMsg, conflictDeckMsg, unsent503Msg];
  process.stdout.write(JSON.stringify(out));
})();
"""


def test_saving_sends_expected_parent_and_never_overwrites_a_moved_branch() -> None:
    r = _node_json(_APP_JS)
    assert isinstance(r, dict)
    assert r["checkOnly"] == [0, 0, True, True, 1, "t1"]
    assert r["staleCheck"] == [None, 0, 1, "t1"]
    assert r["movedRescue"] == [0, 1, 0, "main", True, True]
    assert r["invalidReceipts"] == [[1, 1, 0, "main", "deck@v", "t1", True, True, 1]] * 11
    assert r["validationFailures"] == [["t2", 2, False, False, 1, None, "warning"]] * 3
    # own variant names the observed draft stamp t0 (#2312); a new variant names none
    # (undefined here, dropped by JSON.stringify in the real api call)
    assert r["own"] == [[["main", "deck@v", "deck@v", "t0"]], False]
    assert r["newVariant"] == [[["neu", None, "deck@v", None]], ["main"], "neu"]
    assert r["precheck"] == [0, True, True]
    # race: exactly one POST, refused by the server, never retried, main untouched
    assert r["race"] == [1, True, "deck@other-tab", True, 0]
    assert r["rescue"] == [
        [["main", "deck@v", "deck@v"], ["rettung", None, "deck@v"]],
        False,
        "rettung",
        "deck@other-tab",
    ]
    assert r["otherBranch"] == [0, True, "deck@v"]
    assert r["clicks"] == [1, 2]  # one POST; the other clicks are told, not dropped silently
    assert r["busy"] == [1, ["Speicher belegt, bitte erneut versuchen."], False]
    assert r["rescueDeleteFails"] == [1, "rettung2", True, 0]
    assert r["rescueAgain"] == 2  # now on the new variant itself: a normal save, no new branch
    assert r["same"] == ["main"] and r["sameOther"] == [] and r["sameNoop"] is None
    assert r["sameQty"] == [] and r["sameZone"] == []
    assert r["lost"] == [
        0,
        False,
        "deck@lost",
        True,
        False,
        True,
    ]  # stale flag cleared, no guessed cause
    assert r["lostNew"] == [0, "neu", "deck@x", ["main"], True, False]
    assert r["takenNew"] == [0, "main", [], True]
    # switched while saving: the POST went to the deck and variant of the click, the editor
    # state stays that of the newly opened one, the selectors were locked, a discard waits
    assert r["switchOk"] == [
        1,
        "d@0000000000000001",
        "variant2",
        "deck@w",
        False,
        False,
        True,
        [],
        [True, True],
        [False, False],
    ]
    assert r["switchOkToast"] == 1
    # the list in the editor differs from the saved one: an unsent draft on the new base, synced;
    # the save first flushes this tab's pending draft autosave (#2312), hence the extra sync
    assert r["loadDuring"] == ["d@0000000000000001", True, True, 1]
    assert r["editDuring"] == ["d@0000000000000001", True, True, 2]
    assert r["cleanSave"] == [False, False, 1]
    assert r["adoptDuring"] == [0, False]
    assert r["reloadDuring"] == [0, 1]
    assert r["newVariantDeck"] == [["d"], ["main"]]
    assert r["sameDeck"] == [["d"], ["d"]]
    assert r["switchDeck"] == [1, "main", "deck@q", False, "d"]
    # the base of the click is posted, never the one of the deck or variant opened meanwhile
    assert r["switchDeckEarly"] == [1, "d", "deck@q", ["deck@v", "deck@v"]]
    assert r["switch409"] == [1, "variant2", "deck@w", False, True, ["deck@v", "deck@v"]]
    assert r["switchStale"] == [0, "variant2", False]
    assert r["switchNew"] == [1, True, "variant2", "deck@w", ["main"], True]
    # the stale notice names the loss of reloading and wires both buttons
    pill, labels = r["staleBox"]
    assert "Save it as a new variant to keep your work" in pill and "reload to lose it" in pill
    assert labels == ["Save as new variant", "Discard draft and load latest revision"]
    assert r["staleNew"] == [1, 0] and r["staleDiscard"] == [
        ["main"],
        ["delete", "decks", "branch"],
    ]
    assert r["discardOrder"] == [
        "delete",
        "decks",
        "branch",
    ]  # one click series: delete, reload both
    assert r["lostOther"] == [0, True]
    assert r["copyExists"] == [0, True, "main"]
    assert r["lostDraft"] == ["main"] and r["lostDraftOther"] == []
    # scenario a: a save while a variant loads writes nothing and never says "gespeichert"
    # while main loads the editor still is "test" (deck, variant, base and list switch together)
    assert r["scenarioA"] == [["test", "deck@t"], 0, "deck@v", True, False]
    assert r["scenarioAAfter"] == 1
    assert r["scenarioDeck"] == [0, True]
    assert r["scenarioDeckList"] == [0, True]
    # scenario b: the old notice goes at once; a discard while loading deletes nothing
    # the old notice is replaced by "lädt" at once; a discard while loading deletes nothing
    assert r["scenarioB"] == [True, True, [], True]
    assert r["cardsAtClick"] == [["c1"]]
    assert r["sameOtherBase"] == []
    after_fail, fail_posts, fail_deletes, fail_toasts = r["loadFail"]
    assert after_fail == ["test", "deck@t", "test", ["Speicher belegt, bitte erneut versuchen."]]
    assert fail_posts == 0 and fail_deletes == 0 and fail_toasts == 3
    assert "Load failed; nothing was saved" in r["loadFailBox"]
    assert "Retry loading" in r["loadFailBox"]
    assert r["loadRecovered"] == ["main", [["main", "deck@v"]]]
    # main's late answer is never applied and loads nothing (no pool load for a dropped answer)
    assert r["lateAnswer"] == ["c", "deck@c", ["cmd1", "C1"], 1, 1]
    assert r["latePool"] == ["c", "deck@c", 1]
    assert r["lateFail"] == ["c", ["c"], False, []]  # a dropped load's failure is not shown
    assert r["editAfterFail"][:3] == ["test", [["test", "deck@t"]], True]
    assert r["failToast"] == "Load failed. Nothing was saved. Retry loading the variant."
    assert r["retry"] == ["main", "deck@v"]
    assert r["editBeforeFail"] == ["test", [["test", "deck@t"]], True]
    assert r["unsentSwitch"] == ["test", "test", 0, True]
    assert r["loadingBox"] == ["Loading variant …", 0]
    assert r["heldBack"] == [0, True]
    assert r["editDuringLoad"] == ["test", 0, ["test"], True]
    assert r["deckFail"] == ["d", "test", "deck@t", "d", 1]
    assert r["deckSameName"] == ["d2", "test", "deck@t2"]
    assert r["deckEdit"] == ["d2", "test", ["test"], []]
    assert r["editInFailedDeck"] == ["d", ["test"], True]
    assert r["putWhileLoading"] == []
    assert r["nameRace"] == [1, False, True, "main"]
    assert r["load"] == [True, "deck@b"] and r["afterLoad"] == [0, True]
    assert r["loadOk"] == [False, "deck@v"]
    assert r["deleted"] == 1
    # #1739: all three DELETE .../draft calls pass expected_updated_at, skip DELETE without stamp, and handle 409 cleanly
    assert r["delSameStamp"] == [["2026-11-23T10:00:00.000001Z"], False]
    # #2312: a draft with another stamp than this tab's is not deleted at all
    assert r["delSame409"] == [
        [],
        True,
        0,
        True,
        "Conflict: the draft changed in another tab",
        ["Save as new variant", "Load latest revision"],
    ]
    assert r["delStaleStamp"] == [
        ["2026-11-23T10:00:00.000003Z"],
        ["delete", "decks", "branch"],
    ]
    assert r["delStale409"] == [
        ["2026-11-23T10:00:00.000004Z"],
        True,
        True,
        True,
        ["delete"],
        0,
        0,
        "Conflict: the draft changed in another tab",
        ["Save as new variant", "Load latest revision"],
    ]
    assert r["delStaleEmpty"] == [[], ["decks", "branch"]]
    assert r["delNewStamp"] == [["2026-11-23T10:00:00.000005Z"], "neu1739a"]
    assert r["delNew409"] == [["2026-11-23T10:00:00.000006Z"], "neu1739b", True, False, 0, False]
    assert r["delNewEmpty"] == [[], "neu1739c"]
    # #1745 Paket 1: Punkt 1 — flushLocal during active load distinguishes deferred save from error
    deferred_text = (
        "Loading is still in progress. Your changes will be saved as a draft immediately afterward. "
        "Nothing was switched."
    )
    assert r["flushDeferredDeck"] == ["d", "d", [deferred_text], ["test"], True]
    assert r["flushDeferredSecond"] == ["test", [deferred_text], ["test"], True]
    assert "could not be saved as a draft" not in deferred_text
    # #1745 Paket 1: Punkt 2 — loadBranch returns boolean; openNewDeckModal keeps abort toast
    assert r["loadBranchBool"] == [True, False, True, False]
    assert r["newDeckOk"] == [True, "Deck “Alpha” created.", []]
    assert r["newDeckAborted"] == [
        "d",
        "The list changed while loading. Nothing was switched, and your changes remain in the open variant.",
        False,
        [],
    ]
    assert r["newDeckSupersededErr"] == [
        "d",
        "c",
        ["Deck “Gamma” was created but not opened because another switch took precedence."],
        [],
    ]
    assert "Deck “Gamma” created." not in r["newDeckSupersededErr"][2]
    # #1745 Paket 1: Punkt 3a & 3b — kill surviving mutations on discardStaleDraft and retryLoad
    assert r["discardStaleArgs"] == [[[{"discardLocal": True}]], [], False, "deck@v", True, []]
    assert r["retryDuringCommit"] == [0, ["decks"], 1]
    # #1745 Paket 1: Punkt 4 — draft PUT 409 lock notice in banner, toast and flushLocal
    (
        put409_toast,
        banner_texts,
        delete409_banner_texts,
        branch_msg,
        deck_msg,
        unsent_503_msg,
    ) = r["conflictNotices"]
    assert "Entwurf in anderem Tab geändert" in put409_toast
    assert "switch decks or variants" in put409_toast and "load the latest revision" in put409_toast
    assert banner_texts[0] == "Conflict: the draft changed in another tab"
    assert any(
        "switch decks or variants" in part and "load the latest revision" in part
        for part in banner_texts
    )
    assert delete409_banner_texts[0] == "Conflict: the draft changed in another tab"
    assert not any("switch decks or variants" in part for part in delete409_banner_texts)
    assert not any("locked" in part for part in delete409_banner_texts)
    for msg in (branch_msg, deck_msg):
        assert "Draft conflict" in msg and "not saved as a draft" in msg
        assert "Switching decks or variants" in msg and "load the latest revision" in msg
    assert (
        unsent_503_msg
        == "Unsaved changes could not be saved as a draft. Nothing was switched, so the changes are not lost."
    )


def test_the_compile_request_never_names_a_branch() -> None:
    """#1727: compile with ``save`` writes into the server's ``module:<package>`` branch; the
    UI sends no ``branch`` (a client branch such as main would be an unchecked write)."""
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    start = app.index("/modules/compile`")
    body = app[app.index("{", start) : app.index("});", start)]
    assert "module_ids" in body and "save:" in body
    assert "branch" not in body and "expected_parent" not in body
    assert app.count("/modules/compile`") == 1


def test_builder_strength_summary_and_lazy_card_detail_guards() -> None:
    """#1565: Builder requests detail='summary' for the list, lazily fetches full single-card
    details on modal open with stale-modal guards, and leaves tierliste.js on full responses."""
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    block = app_js[
        app_js.index("async function showStrengthBreakdown(") : app_js.index(
            "async function loadCardTrend("
        )
    ]
    for required in (
        'detail: "summary"',
        'detail: "full", card_id: card.card_id',
        "!Array.isArray(st.components)",
        "strengthRef.map.set(card.card_id, fullCard)",
        "!into.isConnected",
        "state.modalCardId !== card.card_id",
        "state.strength !== strengthRef",
    ):
        assert required in block, required
    for forbidden in ("innerHTML", "outerHTML", "style:", ".toFixed(", ".toPrecision("):
        assert forbidden not in block, forbidden
    assert not re.search(r"\bR[123]\b", block)

    tierliste_js = (STATIC / "tierliste.js").read_text(encoding="utf-8")
    assert 'detail: "summary"' not in tierliste_js


# --- #1828 Paket 1: the batch interim is honest in words and in numbers -------------------------

# --- #1852: draws and aborted games are their own classes in the result box and the games table --


# --- #1857: a series that replayed failed games says so, in the line and in the status ----------


# --- #1828 Paket 3: paired interim per look, partial result, seed pair table ---------------------


# the mock num() has an ASCII minus; the real StudioUI.num prints the typographic one


# --- #1872 review fixes: threshold, censored pairs, one meaning of "Teilergebnis" -----------------


# --- #1858: batch table_size 2..8 seats parity and duration note guards --------------------------


def test_a_toast_never_takes_the_click_of_the_button_it_covers() -> None:
    """The browser test that found this (#2251 reconnect) does not run in CI (#2489)."""
    css = (STATIC / "base.css").read_text(encoding="utf-8")
    rule = re.search(r"^#toast\{([^}]*)\}", css, re.MULTILINE)
    assert rule is not None and "pointer-events:none" in rule.group(1)


def test_every_css_variable_without_fallback_is_defined() -> None:
    """An undefined ``var(--x)`` makes the declaration invalid: a chart line turns invisible."""
    import re

    defined: set[str] = set()
    for path in _files("*.css") + _files("*.html") + _files("*.js"):
        text = path.read_text(encoding="utf-8")
        defined.update(re.findall(r"""(--[\w-]+)["']?\s*:""", text))
        defined.update(re.findall(r"""setProperty\(\s*["'](--[\w-]+)["']""", text))
    missing = sorted(
        f"{path.name}: {name}"
        for path in _files("*.css")
        for name in re.findall(r"var\(\s*(--[\w-]+)\s*\)", path.read_text(encoding="utf-8"))
        if name not in defined
    )
    assert missing == []
