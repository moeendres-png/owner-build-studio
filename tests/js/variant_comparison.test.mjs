import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";

// The series evidence of commander-playtest-lab is not part of this Studio. Its helpers were called
// here without existing, which broke the variant comparison, the swap helper and the cut view.
test("no page calls the series helpers this Studio does not have", () => {
  const folder = new URL("../../src/owner_build_studio/static/", import.meta.url);
  for (const file of readdirSync(folder).filter((name) => name.endsWith(".js"))) {
    assert.doesNotMatch(readFileSync(new URL(file, folder), "utf8"), /deckSeries\w+\(|openPairedWithPreset\(/, file);
  }
});
