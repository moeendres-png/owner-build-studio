"use strict";
// The tier list: one S-F board per commander, read once from /api/ratings; the table size is worked out here.
// Value, tier and rank follow the rule of ratings.py, and a test compares every card with the server.

const TierBoard = (() => {
  const TIERS = ["S", "A", "B", "C", "D", "F"];
  const KINDS = ["Creature", "Planeswalker", "Instant", "Sorcery", "Artifact", "Enchantment", "Battle"];
  const front = (card) => card.type_line.split("//", 1)[0];

  function isKind(card, kind) {
    if (!kind) return true;
    if (kind === "Land") return card.land;
    return !card.land && front(card).includes(kind);
  }
  function isOwner(card, owner) {
    if (owner === "mine") return card.owned;
    if (owner === "free") return card.owned && card.free > 0;
    if (owner === "missing") return !card.owned;
    return true;
  }
  const rolesOf = (card) => [...new Set([card.role, card.second_role])].filter(Boolean);
  // How many rated cards the role filter would leave, per role; a second role counts like the first.
  function roleCounts(cards) {
    const count = {};
    for (const card of cards) if (card.tier) for (const key of rolesOf(card)) count[key] = (count[key] || 0) + 1;
    return count;
  }
  function filter(cards, { query = "", owner = "", kind = "", role = "" } = {}) {
    const term = query.trim().toLocaleLowerCase();
    return cards.filter((card) => isOwner(card, owner) && isKind(card, kind) &&
      (!role || rolesOf(card).includes(role)) &&
      (!term || [card.name, card.type_line, card.reason, card.reason_en].some((text) => text && text.toLocaleLowerCase().includes(term))));
  }
  // Best first; at the same value the name decides, so the order never hides a second ranking.
  function group(cards) {
    const tiers = Object.fromEntries(TIERS.map((tier) => [tier, []]));
    for (const card of cards) if (card.tier) tiers[card.tier].push(card);
    for (const row of Object.values(tiers)) row.sort((a, b) => b.h - a.h || a.name.localeCompare(b.name, "en"));
    return tiers;
  }
  const unrated = (cards, status) => cards.filter((card) => card.status === status);
  // Without imported card data no card has a type, and the type filter would only hide cards.
  const hasTypes = (cards) => cards.some((card) => card.type_line);
  // Start with the own cards, but never with an empty board: a new studio has no collection yet.
  const firstOwner = (data) => (data.counts.owned_rated ? "mine" : "");
  // Lower bound of each tier, the same as in ratings.py (a test compares them).
  const FROM = { S: 90, A: 75, B: 60, C: 45, D: 25, F: 0 };
  const tierAt = (value) => TIERS.find((tier) => value >= FROM[tier]);
  // Value at a table size: read at 4, 6 and 8 players, halfway at 5 and 7. The same rule as ratings.value_at.
  function at(card, players) {
    const delta = { 4: card.d4, 5: card.d4 / 2, 6: 0, 7: card.d8 / 2, 8: card.d8 }[players];
    return Math.max(0, Math.min(100, Math.floor(card.h6 + delta + 0.5)));
  }
  // Another table size: value, tier and place among the cards of the same role.
  function seat(cards, players) {
    const values = {};
    for (const card of cards) if (card.tier) {
      card.h = at(card, players);
      card.tier = tierAt(card.h);
      (values[card.role] ||= []).push(card.h);
    }
    for (const row of Object.values(values)) row.sort((a, b) => b - a);
    for (const card of cards) if (card.tier) card.role_rank = values[card.role].indexOf(card.h) + 1;
  }
  // The best other cards for the same task: what you would weigh this card against.
  const rivals = (cards, card, count) => cards.filter((other) => other.tier && other.role === card.role && other.oracle_id !== card.oracle_id)
    .sort((a, b) => b.h - a.h || a.name.localeCompare(b.name, "en")).slice(0, count);
  return { TIERS, KINDS, FROM, at, filter, firstOwner, group, hasTypes, rivals, roleCounts, seat, tierAt, unrated };
})();
if (typeof module !== "undefined" && module.exports) module.exports = TierBoard;

if (typeof document !== "undefined") (() => {
  const { h, num } = StudioUI, text = StudioLocale.text;
  const $ = (id) => document.getElementById(id);
  const DECKS = { chulane: "Chulane, Teller of Tales", tam: "Tam, the Possibility" };
  const deck = Object.keys(DECKS).find((key) => DECKS[key] === StudioCommander.current) || "chulane";
  const PAGE = 48;
  const CONFIDENCE = { s: text("certain", "sicher"), m: text("medium", "mittel"), u: text("uncertain", "unsicher") };
  const ROLES_EN = {
    ramp: "Ramp", fixing: "Fixing", land: "Land", kartenvorteil: "Card advantage", suche: "Tutor", entfernung: "Removal",
    massenentfernung: "Board wipe", konter: "Counterspell", schutz: "Protection", bounce: "Return to hand", landfall: "Landfall",
    planeswalker: "Planeswalker", motor: "Engine", token: "Tokens", abschluss: "Finisher", rueckholung: "Recursion",
    stoerung: "Disruption", koerper: "Body without a role", sonstiges: "Other",
  };
  const KIND_DE = {
    Creature: "Kreaturen", Planeswalker: "Planeswalker", Instant: "Spontanzauber", Sorcery: "Hexereien",
    Artifact: "Artefakte", Enchantment: "Verzauberungen", Battle: "Schlachten",
  };
  let players = Number(StudioUI.recall("studio.tierlist.players", "6"));
  if (![4, 5, 6, 7, 8].includes(players)) players = 6;
  let data = null, chosen = null;
  let task = "";
  // D and F stay folded: they hold most cards and hardly any decision.
  const shown = { S: PAGE, A: PAGE, B: PAGE, C: PAGE, D: 0, F: 0 };
  const role = (key) => (key ? text((data && data.roles_en && data.roles_en[key]) || ROLES_EN[key] || key, (data && data.roles && data.roles[key]) || key) : "");
  const button = (label, onclick, props = {}) => h("button", { type: "button", onclick, ...props }, label);
  const rememberCommander = (name) => {
    try { localStorage.setItem("studio-commander", name); } catch (error) { /* private mode */ }
  };

  function options(select, entries) {
    const before = select.value;
    select.replaceChildren(...entries.map(([value, label]) => h("option", { value }, label)));
    if (entries.some(([value]) => value === before)) select.value = before;
  }
  // A list built anew loses the keyboard focus: give it back to the same control.
  const refocus = (selector) => document.querySelectorAll(selector)[0]?.focus({ preventScroll: true });
  function controls() {
    $("decks").replaceChildren(...Object.entries(DECKS).map(([key, name]) => h("a", {
      href: "bewertungen.html?commander=" + encodeURIComponent(name),
      "data-deck": key,
      "aria-current": key === deck ? "page" : null,
      onclick: () => rememberCommander(name),
    }, h("img", { src: StudioUI.portrait?.(name), alt: "", referrerPolicy: "no-referrer" }),
    h("span", {}, h("b", {}, name.split(",")[0]), h("small", {}, name.split(",")[1].trim())))));
    $("usage").href = "tierliste.html?commander=" + encodeURIComponent(DECKS[deck]);
    $("seats").replaceChildren(...[4, 5, 6, 7, 8].map((count) => button(
      count === 4 ? text("4 players", "4 Spieler") : String(count),
      () => { players = count; StudioUI.remember("studio.tierlist.players", String(count)); controls(); reseat(); refocus(`[data-players="${count}"]`); },
      { "aria-pressed": String(count === players), "aria-label": `${count} ${text("players", "Spieler")}`, "data-players": String(count) })));
  }
  function filterOptions() {
    options($("owner"), [
      ["mine", text("My collection", "Meine Sammlung")],
      ["free", text("My collection, available", "Meine Sammlung, frei")],
      ["missing", text("Not owned", "Nicht in der Sammlung")],
      ["", text("All cards", "Alle Karten")],
    ]);
    options($("kind"), [["", text("All types", "Alle Typen")], ["Land", text("Lands", "Länder")],
      ...TierBoard.KINDS.map((kind) => [kind, text(kind === "Sorcery" ? "Sorceries" : kind + "s", KIND_DE[kind])])]);
    $("kind").disabled = !TierBoard.hasTypes(data.cards);
    $("kind").title = $("kind").disabled ? text("Card types need imported card data", "Kartentypen brauchen importierte Kartendaten") : "";
  }
  // One tap per role, with what the other filters leave in it. Roles without a card are not offered.
  function roleChips(cards) {
    const count = TierBoard.roleCounts(cards), rated = cards.filter((card) => card.tier).length;
    const chip = (key, label, n) => button([label, h("small", {}, num(n, 0))], () => { task = task === key ? "" : key; render(); refocus(`[data-role="${key || "all"}"]`); },
      { class: "chip", "data-role": key || "all", "aria-pressed": String(task === key) });
    $("role").replaceChildren(chip("", text("All roles", "Alle Aufgaben"), rated),
      ...Object.keys(data.roles).filter((key) => count[key] || key === task)
        .sort((a, b) => (count[b] || 0) - (count[a] || 0)).map((key) => chip(key, role(key), count[key] || 0)));
  }

  function picture(card, side = "image_front") {
    if (!card[side]) return h("span", { class: "noimage" }, card.name);
    const image = h("img", { src: card[side], alt: card.name, loading: "lazy", referrerPolicy: "no-referrer" });
    image.addEventListener("error", () => image.replaceWith(h("span", { class: "noimage" }, card.name)), { once: true });
    return image;
  }
  const artOf = (card) => card.image_front && card.image_front.replace("/normal/", "/art_crop/");
  // Where the card would stand at a six-player table, when this table moves it to another tier.
  const usualWords = (card) => {
    const usual = TierBoard.tierAt(card.h6);
    return usual === card.tier ? "" : text(`${usual} at 6 players`, `${usual} bei 6 Spielern`);
  };
  function moved(card) {
    const words = usualWords(card), usual = TierBoard.tierAt(card.h6);
    if (!words) return null;
    const up = TierBoard.TIERS.indexOf(card.tier) < TierBoard.TIERS.indexOf(usual);
    return h("span", { class: up ? "up" : "down", title: words }, `${up ? "▲" : "▼"} ${usual}`);
  }
  // S to B show the whole card, and the better the tier the larger it is. Below that a line is enough.
  function tile(card) {
    const label = [`${card.name}, ${card.tier} ${card.h}`, role(card.role), card.owned ? text("owned", "in der Sammlung") : "", usualWords(card),
      card.confidence === "u" ? CONFIDENCE.u : ""].filter(Boolean).join(", ");
    const line = !["S", "A", "B"].includes(card.tier);
    return button([
      line ? (card.image_front ? h("img", { src: artOf(card), alt: "", loading: "lazy", referrerPolicy: "no-referrer" }) : h("span", {})) : picture(card),
      h("span", { class: "meta" }, h("b", {}, card.h), line ? h("span", { class: "name" }, card.name) : null,
        h("span", { class: "role" }, role(card.role)), moved(card),
        card.confidence === "u" ? h("span", { class: "unsure", title: CONFIDENCE.u }, "?") : null,
        card.owned && $("owner").value !== "mine" && $("owner").value !== "free"
          ? h("span", { class: "mine", title: text("In your collection", "In deiner Sammlung") }, "✓") : null),
    ], () => choose(card), { class: "tile", "data-id": card.oracle_id, "aria-label": label, "aria-pressed": String(chosen === card.oracle_id) });
  }
  function tierRow(tier, cards) {
    const visible = cards.slice(0, shown[tier]);
    const more = cards.length - visible.length;
    return h("section", { class: "tier", "data-tier": tier, "aria-label": `Tier ${tier}` },
      h("h2", {}, tier, h("small", {}, `${num(cards.length, 0)} ${cards.length === 1 ? text("card", "Karte") : text("cards", "Karten")}`)),
      h("div", { class: "tiles" }, visible.map(tile),
        more ? button(visible.length ? text(`${num(more, 0)} more`, `${num(more, 0)} weitere`) : text(`Show ${num(cards.length, 0)} cards`, `${num(cards.length, 0)} Karten zeigen`),
          () => { shown[tier] += PAGE; render(); }, { class: "more" }) : null,
        !cards.length ? h("span", { class: "muted" }, text("No card with these filters", "Keine Karte mit diesen Filtern")) : null));
  }
  function withoutValue(cards) {
    const sorted = data.by_task
      ? [
        text("Excluded during task screening", "Bei der Sichtung nach Aufgaben aussortiert"),
        text("No role in this commander's plan was found during screening; individual good cards may still be among them. They have no value.", "Bei der Sichtung nach Aufgaben wurde keine passende Aufgabe im Plan dieses Commanders erkannt. Einzelne gute Karten können darunter sein. Sie haben keinen Wert."),
      ]
      : [
        text("Excluded without re-reading", "Ohne neues Lesen aussortiert"),
        text("An older working value was at most 55, so these cards were not re-read. Individual good cards may be among them. They have no value.", "Ein älteres Arbeitsurteil lag bei höchstens 55 Punkten, deshalb wurden sie nicht neu gelesen. Einzelne gute Karten können darunter sein. Sie haben keinen Wert."),
      ];
    const rows = [
      ["sorted_out", sorted[0], sorted[1]],
      ["open", text("Unrated", "Noch nicht bewertet"),
        text("Not yet read by the current guide. That says nothing about card quality.", "Noch nicht nach dem heutigen Leitfaden gelesen. Das sagt nichts darüber, wie gut eine Karte ist.")],
    ];
    return rows.map(([status, title, why]) => {
      const found = TierBoard.unrated(cards, status);
      return found.length ? h("details", { class: "unrated", "data-status": status },
        h("summary", {}, `${title}: ${num(found.length, 0)}`), h("p", {}, why),
        h("p", { class: "muted" }, found.slice(0, 60).map((card) => card.name).join(" · ") + (found.length > 60 ? " …" : ""))) : null;
    });
  }
  function render() {
    if (!data) return;
    const rest = TierBoard.filter(data.cards, { query: $("find").value, owner: $("owner").value, kind: $("kind").value });
    roleChips(rest);
    const cards = TierBoard.filter(rest, { role: task });
    $("reset").hidden = !(task || $("find").value || $("kind").value);
    const tiers = TierBoard.group(cards);
    const rated = TierBoard.TIERS.reduce((sum, tier) => sum + tiers[tier].length, 0);
    $("count").textContent = text(`${num(rated, 0)} rated cards`, `${num(rated, 0)} bewertete Karten`);
    $("tiers").replaceChildren(...StudioUI.kids(...TierBoard.TIERS.map((tier) => tierRow(tier, tiers[tier])), ...withoutValue(cards)));
  }

  // 0 to 100 with the tier borders. The band is the average shift of a second reading, 5 to 8 points.
  function scale(card) {
    const from = Math.max(0, card.h - 8), to = Math.min(100, card.h + 8);
    const place = (name, at) => {
      const mark = h("i", { class: name });
      for (const [key, value] of Object.entries(at)) mark.style?.setProperty(key, `${value}%`);
      return mark;
    };
    return h("div", { class: "scale", role: "img", "aria-label": text(`Value ${card.h} of 100, tier ${card.tier}. A second reading moves it by 5 to 8 points on average.`, `Wert ${card.h} von 100, Stufe ${card.tier}. Ein zweites Lesen verschiebt ihn im Mittel um 5 bis 8 Punkte.`) },
      h("div", { class: "steps" }, ...[...TierBoard.TIERS].reverse().map((tier) => h("span", { "data-tier": tier }, tier)),
        place("band", { left: from, width: to - from }), place("here", { left: card.h })),
      h("small", {}, text("The box is the average shift of a second reading, up to 8 points. Single cards move further.", "Der Kasten ist die mittlere Abweichung beim zweiten Lesen, bis 8 Punkte. Einzelne Karten weichen stärker ab.")));
  }
  function seatsBox(card) {
    return h("div", { class: "seatvalues" }, [4, 6, 8].map((count) => [count, TierBoard.at(card, count)]).map(([count, value]) =>
      h("span", { "data-tier": TierBoard.tierAt(value), "data-on": count === players ? "1" : null },
        h("b", {}, value), h("small", {}, `${count} ${text("players", "Spieler")}`))));
  }
  function rivalsBox(card) {
    const pool = TierBoard.filter(data.cards, { owner: $("owner").value });
    const found = TierBoard.rivals(pool, card, 5);
    return found.length ? h("div", { class: "rivals" },
      h("h3", {}, text(`Best others for ${role(card.role)}`, `Die besten anderen für ${role(card.role)}`)),
      h("p", { class: "muted" }, $("owner").selectedOptions?.[0]?.textContent),
      found.map((other) => button([h("b", { "data-tier": other.tier }, other.h), h("span", {}, other.name)], () => choose(other)))) : null;
  }
  function usage(card) {
    const counts = Object.entries(card.usage).sort(([a], [b]) => a.localeCompare(b));
    if (!counts.length) return null;
    return h("p", { class: "muted" }, text("Usage in public decks (does not count): ", "Nutzung in öffentlichen Decks (zählt nicht mit): "),
      counts.map(([bracket, use]) => `${bracket} ${num(use.n, 0)}/${num(use.total, 0)}`).join(" · "));
  }
  function partsBox(card) {
    if (!Array.isArray(card.parts) || card.parts.length !== 5) return null;
    const labels = data.part_labels && data.part_labels[card.role];
    return h("div", { class: "parts" },
      h("h3", {}, text("Sub-marks (0–4)", "Teilnoten (0 bis 4)")),
      ...card.parts.map((mark, index) => {
        const label = labels && labels[index] ? text(labels[index].en, labels[index].de) : `T${index + 1}`;
        const formatted = num(mark, mark % 1 ? 1 : 0);
        return h("div", { class: "part-row" },
          h("span", { class: "part-label" }, label),
          h("meter", { class: "part-meter", min: "0", max: "4", value: String(mark), "aria-label": `${label}: ${formatted} / 4` }),
          h("span", { class: "part-val" }, `${formatted}/4`));
      }));
  }
  function choose(card, quiet = false) {
    chosen = card.oracle_id;
    for (const item of document.querySelectorAll(".tile")) item.setAttribute("aria-pressed", String(item.dataset.id === chosen));
    const owned = card.owned
      ? text(`In your collection, ${num(card.free, 0)} available`, `In deiner Sammlung, ${num(card.free, 0)} frei`)
      : text("Not in your collection", "Nicht in deiner Sammlung");
    const roleLine = role(card.role) + (card.second_role ? ` · ${text("Second role", "Zweitaufgabe")}: ${role(card.second_role)}` : "");
    const rankRow = card.role_rank && card.role_total
      ? [h("dt", {}, text("Rank in role", "Platz in Aufgabe")),
        h("dd", {}, text(`#${num(card.role_rank, 0)} of ${num(card.role_total, 0)} (${role(card.role)})`, `Platz ${num(card.role_rank, 0)} von ${num(card.role_total, 0)} (${role(card.role)})`))]
      : [];
    const targetCardId = card.card_id || (card.oracle_id ? `scryfall:${card.oracle_id}` : "");
    const addHref = card.owned && card.card_id
      ? `${$("usage").href}#inspect=${encodeURIComponent(card.card_id)}&oracle=${encodeURIComponent(card.oracle_id)}`
      : (targetCardId
        ? `index.html?commander=${encodeURIComponent(DECKS[deck])}&unowned=1&open=${encodeURIComponent(targetCardId)}${card.name ? `&open_name=${encodeURIComponent(card.name)}` : ""}`
        : null);
    const inspect = addHref
      ? h("a", {
        class: "button primary",
        href: addHref,
        onclick: () => rememberCommander(DECKS[deck]),
      }, text("Add to deck", "Ins Deck legen"))
      : null;
    $("detail").hidden = false;
    $("detail").replaceChildren(...StudioUI.kids(
      button("×", () => { const last = chosen; $("detail").hidden = true; chosen = null; render(); refocus(`[data-id="${last}"]`); }, { class: "ghost close", "aria-label": text("Close", "Schließen") }),
      h("div", { class: "top" },
        h("div", { class: "faces" }, picture(card), card.image_back ? picture(card, "image_back") : null),
        h("div", {}, h("p", { class: "value" }, h("b", {}, card.tier), h("span", {}, card.h)),
          h("h2", {}, card.name),
          h("p", { class: "muted" }, card.type_line, card.mana_cost ? h("span", {}, text("Mana cost ", "Manakosten ") + card.mana_cost.replace(/[{}]+/g, " ").trim()) : null))),
      scale(card),
      // A reason without an English text stays German and says so to screen readers.
      h("p", { class: "reason", lang: text(card.reason_en ? "en" : "de", "de") }, text(card.reason_en || card.reason, card.reason)),
      h("p", { class: "muted" }, text("Model judgement, not a measured win rate.", "Modellurteil, keine gemessene Siegrate.")),
      inspect ? h("div", { class: "actions" }, inspect) : null,
      seatsBox(card),
      h("dl", {},
        h("dt", {}, text("Role", "Aufgabe")), h("dd", {}, roleLine),
        ...rankRow,
        h("dt", {}, text("Certainty", "Sicherheit")), h("dd", {}, CONFIDENCE[card.confidence]),
        h("dt", {}, text("Collection", "Sammlung")), h("dd", {}, owned),
        h("dt", {}, text("Read on", "Gelesen am")), h("dd", {}, card.date)),
      partsBox(card),
      rivalsBox(card), usage(card)));
    $("detail").setAttribute("data-tier", card.tier);
    if (!quiet) $("detail").focus({ preventScroll: true });
  }
  const wide = () => typeof matchMedia === "function" && matchMedia("(min-width:1200px)").matches;

  // ---------- a new table size moves the cards to their new place ----------
  const spots = () => new Map(Array.from(document.querySelectorAll(".tile"))
    .map((node) => [node.dataset.id, node.getBoundingClientRect()]).filter(([, box]) => box.bottom > 0 && box.top < innerHeight));
  function glide(before) {
    if (!before.size || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    for (const node of document.querySelectorAll(".tile")) {
      const old = before.get(node.dataset.id);
      if (!old) continue;
      const box = node.getBoundingClientRect(), x = old.left - box.left, y = old.top - box.top;
      if (Math.abs(x) + Math.abs(y) < 2) continue;
      node.animate([{ transform: `translate(${x}px,${y}px) scale(${old.width / box.width})`, transformOrigin: "0 0", zIndex: 2 }, { transform: "none", transformOrigin: "0 0", zIndex: 2 }],
        { duration: 420, easing: "cubic-bezier(.2,.75,.2,1)" });
    }
  }
  // Arrow keys walk through the cards; with the details open they follow along.
  function walk(event) {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    const here = event.target.closest && event.target.closest(".tile");
    if (!step || !here) return;
    const all = Array.from(document.querySelectorAll(".tile"));
    let next = all[all.indexOf(here) + step[0]];
    if (step[1]) {
      const a = here.getBoundingClientRect(), middle = a.left + a.width / 2;
      next = all.map((node) => [node, node.getBoundingClientRect()])
        .filter(([, b]) => (step[1] > 0 ? b.top >= a.bottom - 2 : b.bottom <= a.top + 2))
        .sort(([, b], [, c]) => step[1] * (b.top - c.top) || Math.abs(b.left + b.width / 2 - middle) - Math.abs(c.left + c.width / 2 - middle))
        .map(([node]) => node)[0];
    }
    if (!next || next === here) return;
    event.preventDefault();
    next.focus();
    if (!$("detail").hidden) choose(data.cards.find((card) => card.oracle_id === next.dataset.id), true);
  }

  // One answer holds every table size, so changing it needs no request.
  function reseat() {
    if (!data) return;
    TierBoard.seat(data.cards, players);
    const before = spots();
    render();
    glide(before);
    const card = chosen && data.cards.find((item) => item.oracle_id === chosen);
    if (card) choose(card, true);
  }
  async function load() {
    controls();
    $("loading").textContent = text("Loading the tier list …", "Tierliste wird geladen …");
    try {
      data = await StudioUI.request(`/api/ratings/${deck}?players=6`);
      TierBoard.seat(data.cards, players);
      filterOptions();
      $("owner").value = TierBoard.firstOwner(data);
      $("loading").textContent = "";
      if ($("how-guide")) {
        $("how-guide").textContent = data.by_task && data.deck === "tam"
          ? text(
            "Every card with a value was read for Tam by the same task-based guide (five sub-marks from 0 to 4) and mapped to 0–100 at a six-player table. Cards from 35 points and all 319 Planeswalkers were read at least twice; the mean counts. The 74 Planeswalkers from 60 points were then ranked by direct comparison, and their values follow that order. S from 90, A from 75, B from 60, C from 45, D from 25, otherwise F.",
            "Jede Karte mit Wert wurde für Tam nach demselben aufgabenbasierten Leitfaden (fünf Teilnoten von 0 bis 4) gelesen und auf 0 bis 100 an einem Tisch mit sechs Spielern abgebildet. Karten ab 35 Punkten sowie alle 319 Planeswalker wurden mindestens zweimal gelesen, gezählt wird das Mittel. Die 74 Planeswalker ab 60 Punkten wurden danach direkt verglichen, ihre Werte folgen dieser Reihenfolge. S ab 90, A ab 75, B ab 60, C ab 45, D ab 25, sonst F."
          )
          : data.by_task
            ? text(
              "Every card with a value was read for this commander by the same task-based guide (five sub-marks from 0 to 4) and mapped to 0–100 at a six-player table. Higher-scoring cards were read at least twice; the mean counts. S from 90, A from 75, B from 60, C from 45, D from 25, otherwise F.",
              "Jede Karte mit Wert wurde für diesen Commander nach demselben aufgabenbasierten Leitfaden (fünf Teilnoten von 0 bis 4) gelesen und auf 0 bis 100 an einem Tisch mit sechs Spielern abgebildet. Höher bewertete Karten wurden mindestens zweimal gelesen, gezählt wird das Mittel. S ab 90, A ab 75, B ab 60, C ab 45, D ab 25, sonst F."
            )
            : text(
              "Every card with a value was read for this commander by the same guide and got a value from 0 to 100 at a six-player table. Cards from 50 points were read twice; the mean counts. S from 90, A from 75, B from 60, C from 45, D from 25, otherwise F.",
              "Jede Karte mit Wert wurde für diesen Commander nach demselben Leitfaden gelesen und bekam einen Wert von 0 bis 100 an einem Tisch mit sechs Spielern. Karten ab 50 Punkten wurden zweimal gelesen, gezählt wird das Mittel. S ab 90, A ab 75, B ab 60, C ab 45, D ab 25, sonst F."
            );
      }
      const c = data.counts;
      const mode = data.by_task ? text(" (role-rubric readings)", " (nach Aufgaben bewertet)") : "";
      $("coverage").textContent = text(
        `Data as of ${data.updated}${mode}: ${num(c.rated, 0)} cards rated, ${num(c.sorted_out, 0)} excluded, ${num(c.open, 0)} unrated. Of your ${num(c.owned, 0)} cards in this pool, ${num(c.owned_rated, 0)} are rated.`,
        `Stand ${data.updated}${mode}: ${num(c.rated, 0)} Karten gelesen, ${num(c.sorted_out, 0)} aussortiert, ${num(c.open, 0)} noch nicht bewertet. Von deinen ${num(c.owned, 0)} Karten in diesem Kartenpool sind ${num(c.owned_rated, 0)} bewertet.`);
      render();
      const wanted = new URLSearchParams(location.hash.slice(1)).get("focus");
      const card = wanted && data.cards.find((item) => item.oracle_id === wanted && item.tier);
      if (card) choose(card);
      else if (wide()) {
        const best = TierBoard.group(TierBoard.filter(data.cards, { owner: $("owner").value }));
        const top = TierBoard.TIERS.flatMap((tier) => best[tier])[0];
        if (top) choose(top, true);
      }
    } catch (error) {
      data = null;
      $("loading").replaceChildren(h("p", {}, text("The tier list could not be loaded.", "Die Tierliste konnte nicht geladen werden.")),
        button(text("Try again", "Erneut versuchen"), load));
    }
  }

  for (const id of ["owner", "kind"]) $(id).addEventListener("change", render);
  $("find").addEventListener("input", render);
  $("reset").addEventListener("click", () => { task = ""; for (const id of ["find", "kind"]) $(id).value = ""; render(); });
  $("tiers").addEventListener("keydown", walk);
  void load();
})();
