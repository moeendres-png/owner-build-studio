"""The page scripts under node, shared by the tests that render them without a browser."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "src" / "owner_build_studio" / "static"
UI = STATIC / "ui.js"

_VM = """
const vm = require("vm");
class FakeNode {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.className = ""; this.attrs = {}; this.open = false; this.hidden = false; }
  get nodeType() { return 1; }
  setAttribute(k, v) { this.attrs[k] = v; }
  hasAttribute(k) { return k in this.attrs; }
  addEventListener() {}
  append(...n) { this.children.push(...n); }
  replaceChildren(...n) { this.children = n; }
}
const text = (value) => ({ nodeType: 3, data: String(value) });
const textOf = (node) => (node.nodeType === 3 ? node.data : node.children.map(textOf).join(" "));
const count = (node, tag) => (node.nodeType === 3 ? 0 : (node.tagName === tag ? 1 : 0)
  + node.children.reduce((n, c) => n + count(c, tag), 0));
const ctx = {
  console, Promise, Map, Set, Error, Number, Math, Array, Object, String, Boolean, JSON, encodeURIComponent, Intl,
  URL, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {} },
  location: { pathname: "/index.html", search: "", href: "http://127.0.0.1/index.html" },
  window: { matchMedia: () => ({ matches: false }) },
  document: { documentElement: { dataset: {} }, addEventListener() {}, querySelectorAll: () => [], getElementById: () => null,
    createElement: (t) => new FakeNode(t), createTextNode: text },
  fetch: async (path) => {
    if (globalThis.__answers && globalThis.__answers[path]) {
      return { ok: true, status: 200, statusText: "OK", json: async () => globalThis.__answers[path] };
    }
    throw new Error("no network in this test: " + path);
  },
};
// Scripts of the page, run in the same context as ui.js (their top-level names are shared).
const load = (file, names) => vm.runInContext(
  require("fs").readFileSync(file, "utf8") + names.map((n) => `\\nglobalThis.${n} = ${n};`).join(""), ctx);
vm.createContext(ctx);
vm.runInContext(__UI__ + "\\nglobalThis.StudioUI = StudioUI;", ctx);
const UI = ctx.StudioUI;
"""


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed: real-ui.js tests NOT_RUN, not a pass")
    return node


def _run_node(body: str) -> object:
    script = _VM.replace("__UI__", json.dumps(UI.read_text(encoding="utf-8"))) + body
    done = subprocess.run(
        [_node(), "-"], input=script, capture_output=True, text=True, check=False, cwd=STATIC
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)


def _ui_prelude() -> str:
    ui = (STATIC / "ui.js").read_text(encoding="utf-8")
    language = ui[ui.index("const pageIsEnglish") : ui.index("// ---------- toasts")]
    part = ui[ui.index("function _formatNumber(n, opts) {") : ui.index("// Table readiness codes")]
    return (
        "globalThis.StudioUI = (() => {"
        + language
        + part
        + "return {num, pct, numFlex, numSig, workspaceText}; })();\n"
    )


STATIC = Path(__file__).resolve().parents[2] / "src" / "owner_build_studio" / "static"


def _node_json(script: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run(
        [node, "-"], input=script, capture_output=True, text=True, check=True, cwd=STATIC
    )
    return json.loads(done.stdout)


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
