"use strict";
// Commander Studio: the one app shell. Every page carries an empty <header id="brand" class="app-shell">
// and this script (loaded right after it) fills it, so the brand, the area links, the commander
// pick, the status chip and the theme toggle exist once and cannot drift between pages. ui.js adds the
// behaviour (current page, commander badge, theme, bridge and data state). No HTML strings: DOM only.

(() => {
  const SVG = "http://www.w3.org/2000/svg";
  // One string table per language, selected by the page’s <html lang>. Hrefs and ids never change.
  const GERMAN_TEXTS = {
    areas: ["Tisch", "Deckbau", "Tierliste", "Deck-Browser", "Daten"],
    areasLabel: "Bereiche",
    statusTitle: "Datenlage und Studio-Status",
    popLabel: "Status des Studios",
    dataHeading: "Datenlage",
    dataLoading: "Datenlage wird geladen …",
    commanderChoose: "Commander wählen",
  };
  // ---- English texts (lang="en") ----
  const ENGLISH_TEXTS = {
    areas: ["Table", "Build", "Tier list", "Deck browser", "Data"],
    areasLabel: "Areas",
    statusTitle: "Data coverage and studio status",
    popLabel: "Studio status",
    dataHeading: "Data coverage",
    dataLoading: "Loading data coverage …",
    commanderChoose: "Choose commander",
  };
  // ---- end English texts ----
  const T = document.documentElement && document.documentElement.lang === "en" ? ENGLISH_TEXTS : GERMAN_TEXTS;
  const AREA_HREFS = ["tisch.html", "index.html", "bewertungen.html", "decks.html", "daten.html"];
  // One line icon per area, in the order of AREA_HREFS: a fanned hand, a curve of columns, ranked rows,
  // a pile of decks, a drum of data. They only repeat the label next to them.
  const AREA_ICONS = [
    "M8.5 4.5h7v12h-7zM8.5 7.5 4.6 8.9l3.3 9.2 2.6-.9M15.5 7.5l3.9 1.4-3.3 9.2-2.6-.9",
    "M4 20v-7h4v7M10 20V5h4v15M16 20v-10h4v10M3 20h18",
    "M4 6h16M4 12h11M4 18h6",
    "M7 4h12v13M5 7h11v13H5z",
    "M5 6c0-1.3 3.1-2.5 7-2.5s7 1.2 7 2.5-3.1 2.5-7 2.5S5 7.3 5 6zM5 6v12c0 1.3 3.1 2.5 7 2.5s7-1.2 7-2.5V6M5 12c0 1.3 3.1 2.5 7 2.5s7-1.2 7-2.5",
  ];
  const AREAS = AREA_HREFS.map((href, index) => [href, T.areas[index]]);
  const script = document.currentScript;
  const shell = (script && script.previousElementSibling && script.previousElementSibling.id === "brand")
    ? script.previousElementSibling : document.getElementById("brand");
  if (!shell || shell.dataset.mounted) return;
  shell.dataset.mounted = "1";

  const make = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    node.append(...kids);
    return node;
  };
  const svg = (tag, attrs) => {
    const node = document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  };

  // brand mark: a deck laid out as three stacks of cards, the way the table shows it
  const mark = svg("svg", { class: "brand-mark", viewBox: "0 0 32 32", "aria-hidden": "true", focusable: "false" });
  for (const d of ["M3 17h7M3 20h7v8H3z", "M12.5 7h7M12.5 10.5h7M12.5 14h7M12.5 17.5h7v10.5h-7z", "M22 12h7M22 15.5h7M22 19h7v9h-7z"]) {
    mark.append(svg("path", { d, fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linejoin": "round", "stroke-linecap": "round" }));
  }
  const title = document.documentElement.lang === "de"
    ? shell.getAttribute("data-de-data-title") || shell.dataset.title || ""
    : shell.dataset.title || "";
  const logo = make("a", { class: "logo", href: "tisch.html" }, mark, make("span", { class: "brand-word" }, "Build Studio"));
  const heading = make("h1", { class: "brand-h1" }, logo);
  if (title) heading.append(make("span", { class: "visually-hidden" }, ` – ${title}`));

  const nav = make("nav", { id: "areas", "aria-label": T.areasLabel });
  AREAS.forEach(([href, label], index) => {
    const icon = svg("svg", { class: "area-icon", viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" });
    icon.append(svg("path", { d: AREA_ICONS[index], fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linejoin": "round", "stroke-linecap": "round" }));
    nav.append(make("a", { href }, icon, make("span", {}, label)));
  });

  const chip = make("button", { id: "shell-status", class: "shell-status", type: "button", "aria-expanded": "false", "aria-controls": "shell-pop", "data-tone": "idle", title: T.statusTitle },
    make("span", { class: "shell-dot", "aria-hidden": "true" }),
    make("span", { class: "shell-status-text", id: "shell-status-text", "data-short": "Status" }, "Status"),
    make("span", { class: "shell-status-text shell-gap", id: "shell-gap", hidden: "" }));
  const pop = make("div", { id: "shell-pop", class: "shell-pop", role: "region", "aria-label": T.popLabel, hidden: "" },
    make("section", { id: "shell-pop-data" }, make("h2", {}, T.dataHeading), make("p", { id: "shell-pop-status-text" }, T.dataLoading)));
  const statusWrap = make("span", { class: "shell-status-wrap" }, chip, pop);

  shell.append(heading, nav, make("span", { class: "spacer" }));
  shell.append(statusWrap);
  if (shell.dataset.select !== "none") {
    shell.append(make("label", {}, "Commander ", make("select", { id: "commander-select", "aria-label": T.commanderChoose })));
  }
  if (typeof StudioLocale !== "undefined") {
    const languageLabel = StudioLocale.text("Language", "Sprache");
    const language = make("select", { id: "studio-language", "aria-label": languageLabel, title: languageLabel },
      make("option", { value: "en", lang: "en" }, "English"),
      make("option", { value: "de", lang: "de" }, "Deutsch"));
    language.value = StudioLocale.language;
    language.addEventListener("change", () => {
      const problem = StudioLocale.selectLanguage(language.value);
      if (problem) {
        language.value = StudioLocale.language;
        StudioUI.fail(problem);
      }
    });
    shell.append(language);
  }
  shell.append(make("button", { id: "theme-toggle", type: "button", class: "ghost" }));
})();
