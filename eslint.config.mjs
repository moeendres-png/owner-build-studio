// One question only: does a page script call something that no page script defines?
// The pages share one global scope, so every top-level name of static/*.js counts as defined.
import { readdirSync, readFileSync } from "node:fs";

const folder = new URL("src/owner_build_studio/static/", import.meta.url);
const shared = {};
for (const file of readdirSync(folder).filter((name) => name.endsWith(".js"))) {
  for (const [, name] of readFileSync(new URL(file, folder), "utf8").matchAll(/^(?:async )?(?:function|const|let|var|class) ([\w$]+)/gm)) shared[name] = "writable";
}
const browser = "AbortController Blob CSS CompressionStream CustomEvent Event FormData Image IntersectionObserver MutationObserver Option ResizeObserver Response TextDecoder TextEncoder URL URLSearchParams alert cancelAnimationFrame clearInterval clearTimeout confirm console crypto document fetch getComputedStyle history innerHeight innerWidth localStorage location matchMedia navigator performance prompt queueMicrotask requestAnimationFrame requestIdleCallback sessionStorage setInterval setTimeout structuredClone window HTMLDialogElement HTMLElement Element Node module require globalThis";

export default [{
  files: ["src/owner_build_studio/static/*.js"],
  languageOptions: { sourceType: "script", ecmaVersion: 2024, globals: { ...Object.fromEntries(browser.split(" ").map((name) => [name, "readonly"])), ...shared } },
  rules: { "no-undef": "error", "no-dupe-keys": "error", "no-unreachable": "error" },
}];
