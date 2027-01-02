import test from "node:test";
import assert from "node:assert";
import { createRequire } from "node:module";
const { scan, redact } = createRequire(import.meta.url)("../js/secret-shield.js");

test("finds and redacts secrets, ignores clean code", () => {
  const code = 'x = 1\npassword = "hunter2hunter"\nk = "AKIAABCDEFGHIJKLMNOP"';
  assert.deepStrictEqual(scan(code).map((f) => f.line).sort(), [2, 3]);
  assert.strictEqual(scan(redact(code)).length, 0);
  assert.strictEqual(scan("def add(a, b): return a + b").length, 0);
});
