import test from "node:test";
import assert from "node:assert";
import { createRequire } from "node:module";
const { diff } = createRequire(import.meta.url)("../js/fix-diff.js");

test("marks changed lines", () => {
  assert.deepStrictEqual(diff("a\nb\nc", "a\nB\nc").map((r) => r.join("")), ["  a", "- b", "+ B", "  c"]);
});
