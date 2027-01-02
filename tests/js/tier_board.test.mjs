import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const T = createRequire(import.meta.url)("../../src/owner_build_studio/static/bewertungen.js");
const card = (name, extra) => ({ name, type_line: "Creature — Elf", reason: "", role: "ramp", land: false, owned: false, free: 0,
  pool_status: "budget_unknown", tier: "A", h: 80, status: "rated", ...extra });

test("groups by tier, best first, then by name", () => {
  const rows = T.group([card("B", { h: 75 }), card("A", { h: 75 }), card("C", { h: 85 }), card("D", { tier: null, h: null, status: "open" })]);
  assert.deepEqual(rows.A.map((c) => c.name), ["C", "A", "B"]);
  assert.equal(T.TIERS.flatMap((t) => rows[t]).length, 3);
});

test("filters by ownership, type, role and text without inventing values", () => {
  const cards = [card("Mine", { owned: true, free: 0 }), card("Forest", { land: true, type_line: "Basic Land" }),
    card("Cheap", { role: "konter", reason: "Konter" })];
  const names = (options) => T.filter(cards, options).map((c) => c.name);
  assert.deepEqual(names({ owner: "mine" }), ["Mine"]);
  assert.deepEqual(names({ owner: "free" }), []);
  assert.deepEqual(names({ kind: "Land" }), ["Forest"]);
  assert.deepEqual(names({ kind: "Creature" }), ["Mine", "Cheap"]);
  assert.deepEqual(names({ role: "konter", query: "KONT" }), ["Cheap"]);
  assert.deepEqual(T.unrated([card("X", { status: "sorted_out" })], "sorted_out").length, 1);
});

test("a studio without own rated cards starts with all cards, not with an empty board", () => {
  assert.equal(T.firstOwner({ collection_available: true, counts: { owned_rated: 0 } }), "");
  assert.equal(T.firstOwner({ collection_available: true, counts: { owned_rated: 3 } }), "mine");
});

test("without card data the type filter is off instead of guessing", () => {
  assert.equal(T.hasTypes([card("A", { type_line: "", land: null })]), false);
  assert.equal(T.hasTypes([card("A", { type_line: "", land: null }), card("Forest", { type_line: "Basic Land", land: true })]), true);
});

test("StudioUI.displayDeckNote localizes Repo-Startdeck notes in EN mode only", async () => {
  const fs = await import("node:fs");
  const vm = await import("node:vm");
  const source = fs.readFileSync(new URL("../../src/owner_build_studio/static/ui.js", import.meta.url), "utf8");
  const run = (lang) => {
    const context = {
      document: { documentElement: { lang, dataset: {} }, getElementById: () => null, addEventListener: () => {} },
      window: { matchMedia: () => ({ matches: false }) },
      location: { pathname: "/index.html" },
      localStorage: { getItem: () => null, setItem: () => {} },
      console,
      setTimeout,
      clearTimeout,
    };
    vm.createContext(context);
    return vm.runInContext(`${source}; StudioUI.displayDeckNote`, context);
  };
  const en = run("en");
  assert.equal(en("Repo-Startdeck aus chulane_current.txt"), "Starter deck from chulane_current.txt");
  assert.equal(en("My custom note"), "My custom note");
  assert.equal(en(""), "");
  const de = run("de");
  assert.equal(de("Repo-Startdeck aus chulane_current.txt"), "Repo-Startdeck aus chulane_current.txt");
});

test("the value scale uses the tier borders of the server and names the best other cards of a role", () => {
  const python = readFileSync(new URL("../../src/owner_build_studio/ratings.py", import.meta.url), "utf8").match(/TIERS: Final\[[^=]*= \(([\s\S]*?)\n\)/)[1];
  for (const [, tier, low] of python.matchAll(/\("([SABCDF])", (\d+)\)/g)) assert.equal(T.FROM[tier], Number(low), tier);
  assert.equal(Object.keys(T.FROM).length, [...python.matchAll(/\("[SABCDF]"/g)].length);
  assert.equal(T.tierAt(75), "A");
  assert.equal(T.tierAt(74), "B");
  assert.equal(T.at({ h6: 97, d4: 0, d8: 5 }, 8), 100);
  const card = (oracle_id, role, h, tier = "B") => ({ oracle_id, name: oracle_id, role, h, tier });
  const cards = [card("a", "ramp", 60), card("b", "ramp", 70), card("c", "land", 90), card("d", "ramp", 65), { ...card("e", "ramp", 99), tier: null }];
  assert.deepEqual(Array.from(T.rivals(cards, cards[0], 5), (other) => other.oracle_id), ["b", "d"]);
});

test("a role chip counts exactly the cards its filter leaves, second roles included", () => {
  const cards = [card("A", { role: "ramp", second_role: "fixing" }), card("B", { role: "fixing", second_role: "fixing" }),
    card("C", { role: "land", second_role: null }), card("D", { role: "ramp", tier: null })];
  const counts = T.roleCounts(cards);
  assert.deepEqual({ ...counts }, { ramp: 1, fixing: 2, land: 1 });
  for (const [role, n] of Object.entries(counts)) assert.equal(T.filter(cards, { role }).filter((c) => c.tier).length, n, role);
});
