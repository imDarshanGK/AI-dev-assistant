import test from "node:test";
import assert from "node:assert";
import { createRequire } from "node:module";
const { translate } = createRequire(import.meta.url)("../js/trace-translator.js");

test("reads the deepest Python frame and a JS line", () => {
  assert.strictEqual(translate('File "a.py", line 3\nFile "b.py", line 9\nZeroDivisionError').line, 9);
  assert.strictEqual(translate("TypeError: x\n at app.js:12:4").line, 12);
  assert.strictEqual(translate("oops").line, null);
});
