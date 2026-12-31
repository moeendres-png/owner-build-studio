// BUILD-only UI, i18n, plain-text deck export, and zero-AI-cliché contracts for Owner Build Studio.
import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { join } from "node:path";
import { test } from "node:test";

const ROOT = new URL("../../", import.meta.url).pathname;
const STATIC = join(ROOT, "src", "owner_build_studio", "static");
const WEB = join(ROOT, "web");

const BUILD_HTML_PAGES = [
  "tisch.html",
  "index.html",
  "bewertungen.html",
  "tierliste.html",
  "decks.html",
  "daten.html",
  "theme_sources.html",
  "curated_view/index.html",
];

const FORBIDDEN_LINKS = [
  "spielen.html",
  "simulieren.html",
  "partie.html",
  "spieldeck.html",
  "freunde.html",
  "nur_pc.html",
];

const REMOVED_SIM_SCRIPTS = [
  "paired.js",
  "missioncontrol.js",
  "deckseries.js",
  "experiments.js",
  "run_compare.js",
  "plancost.js",
  "kartenauswertung.js",
];

const AI_CLICHE_PATTERNS = [
  /\bdelve into\b/i,
  /\btapestry\b/i,
  /\bunlock the power\b/i,
  /\bseamless(?:ly)?\b/i,
  /\bleverage the power\b/i,
  /\bembark on\b/i,
  /\bin today's fast-paced\b/i,
  /\bcutting-edge\b/i,
  /\bnahtlos(?:e|es|en)?\b/i,
];

async function walk(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(full)));
    else out.push(full);
  }
  return out;
}

test("all 7 BUILD pages + curated_view/index.html default to lang=en with German toggle support", async () => {
  for (const page of BUILD_HTML_PAGES) {
    const html = await readFile(join(STATIC, page), "utf8");
    assert.match(html, /<html\s+lang="en"/i, `${page} must default to <html lang="en">`);
    assert.match(html, /workspace_locale\.js/, `${page} must load workspace_locale.js`);
    assert.match(html, /data-de-/, `${page} must provide German toggle attributes`);
  }
  const shellHtml = await readFile(join(WEB, "shell.html"), "utf8");
  assert.match(shellHtml, /<html\s+lang="en"/i);
  assert.match(shellHtml, /data-de=/);
});

test("zero PLAY/SIM/nur_pc links or removed SIM scripts remain in static/ or web/", async () => {
  const files = [...(await walk(STATIC)), ...(await walk(WEB))];
  for (const file of files) {
    if (!/\.(html|js|mjs|css|py)$/i.test(file)) continue;
    const text = await readFile(file, "utf8");
    for (const forbidden of FORBIDDEN_LINKS) {
      assert.equal(text.includes(forbidden), false, `${file} still references ${forbidden}`);
    }
    for (const script of REMOVED_SIM_SCRIPTS) {
      const re = new RegExp(`(?<![A-Za-z0-9_.-])${script.replace(".", "\\.")}(?![A-Za-z0-9_.-])`);
      assert.equal(re.test(text), false, `${file} still references removed ${script}`);
    }
    // \b keeps identifiers such as commander_label allowed; terminal hints must name this package.
    assert.equal(/commander[_-]lab\b/.test(text), false, `${file} still references commander_lab`);
  }
  const staticNames = (await readdir(STATIC));
  for (const script of REMOVED_SIM_SCRIPTS) {
    assert.equal(staticNames.includes(script), false, `Removed SIM script still exists: ${script}`);
  }
});

test("shell.js navigation exposes only the 5 BUILD areas and no Bridge/Simulation popover", async () => {
  const shellJs = await readFile(join(STATIC, "shell.js"), "utf8");
  assert.match(shellJs, /AREA_HREFS\s*=\s*\["tisch\.html",\s*"index\.html",\s*"bewertungen\.html",\s*"decks\.html",\s*"daten\.html"\]/);
  assert.equal(shellJs.includes("shell-pop-bridge"), false);
  assert.equal(shellJs.includes("shell-pop-sim"), false);
});

test("deck export outputs clean plain-text Commander lists (1 Card Name per line) for CPL PLAY", () => {
  const require = createRequire(import.meta.url);
  const { exportFormatText } = require(join(STATIC, "exportformats.js"));
  const plain = exportFormatText(
    "plain",
    [{ name: "Chulane, Teller of Tales", quantity: 1 }],
    [
      { name: "Sol Ring", quantity: 1 },
      { name: "Forest", quantity: 5 },
      { name: "Augur of Autumn", quantity: 1 },
    ],
  );
  assert.equal(
    plain,
    "1 Chulane, Teller of Tales\n1 Augur of Autumn\n5 Forest\n1 Sol Ring\n",
  );
  const moxfield = exportFormatText(
    "moxfield",
    [{ name: "Tam, the Possibility", quantity: 1 }],
    [{ name: "Arcane Signet", quantity: 1 }],
  );
  assert.equal(
    moxfield,
    "Commander\n1 Tam, the Possibility\n\nDeck\n1 Arcane Signet\n",
  );
});

test("zero AI clichés or filler copy in static HTML/JS and web runtime", async () => {
  const files = [...(await walk(STATIC)), ...(await walk(WEB))];
  for (const file of files) {
    if (!/\.(html|js|mjs)$/i.test(file)) continue;
    const text = await readFile(file, "utf8");
    for (const pattern of AI_CLICHE_PATTERNS) {
      assert.equal(pattern.test(text), false, `${file} matched AI cliché pattern ${pattern}`);
    }
  }
});

test("web/ worker, slots, shell_web, and backend default to English messages", async () => {
  const workerJs = await readFile(join(WEB, "worker.js"), "utf8");
  assert.match(workerJs, /Loading card data/);
  assert.match(workerJs, /OWNER_BUILD_STUDIO_DATA/);
  assert.equal(workerJs.includes("Kartendaten werden geladen"), false);
  assert.equal(workerJs.includes("Prüfsumme stimmt nicht"), false);

  const backendPy = await readFile(join(WEB, "backend.py"), "utf8");
  assert.match(backendPy, /Internal Studio error\./);
  assert.equal(backendPy.includes("Interner Fehler"), false);
  assert.equal(backendPy.includes("commander_lab"), false);
});
