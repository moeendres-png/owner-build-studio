// Opens pages of a running Owner Build Studio and records read API requests so
// scripts/build_web.py can pre-bake those exact answers.
// Usage: node record.mjs http://127.0.0.1:8765 out.json page.html [page.html ...]

import { existsSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const [base, out, ...pages] = process.argv.slice(2);
const found = new Map();
const chromePath = process.env.PLAYWRIGHT_CHROME_PATH || (existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined);
const browser = await chromium.launch(chromePath ? { executablePath: chromePath, headless: true } : { headless: true });
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  context.on("request", (request) => {
    const url = new URL(request.url());
    if (url.origin !== base || !/^\/(api|img|img-name)(\/|$)/.test(url.pathname)) return;
    const body = request.postData() || "";
    found.set(`${request.method()} ${url.pathname}${url.search}\n${body}`, { method: request.method(), target: url.pathname + url.search, body });
  });
  for (const page of pages) {
    const tab = await context.newPage();
    await tab.goto(`${base}/${page}`);
    await tab.waitForLoadState("networkidle", { timeout: 120000 });
    await tab.close();
  }
} finally { await browser.close(); }
writeFileSync(out, JSON.stringify([...found.values()], null, 1));
console.log(`${found.size} requests recorded across ${pages.length} pages`);
