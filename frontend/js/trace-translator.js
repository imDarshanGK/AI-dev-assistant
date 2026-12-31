/* Trace Translator: paste a stack trace, get plain advice and jump to the line. Runs in the browser. */
(function (root) {
  const HINTS = [
    [/ZeroDivisionError/, "A divisor was zero. Check it before dividing."],
    [/IndexError|ArrayIndexOutOfBounds/, "An index is past the end of a list. Compare it with the length."],
    [/KeyError/, "That key is missing from the dictionary. Check it exists or use .get()."],
    [/AttributeError|NullPointerException|of (undefined|null)/, "A value is empty or not the type you expected. Find where it was set."],
    [/NameError|ReferenceError/, "A name is used before it is defined, or is misspelled."],
    [/TypeError/, "A value has the wrong type for this operation."],
    [/SyntaxError/, "The code could not be parsed. Check brackets and quotes near this line."],
  ];
  function translate(trace) {
    const py = [...trace.matchAll(/File "[^"]+", line (\d+)/g)];
    const other = trace.match(/\.(?:[jt]sx?|java|cpp):(\d+)/);
    const line = py.length ? Number(py[py.length - 1][1]) : other ? Number(other[1]) : null;
    const hint = HINTS.find(([re]) => re.test(trace));
    return { line, hint: hint ? hint[1] : "No match for this error type. Run Analyze for a closer look." };
  }
  Object.assign((root.QX = root.QX || {}), { translate });
  if (typeof module !== "undefined") module.exports = { translate };
  if (!root.document) return;

  const status = document.getElementById("communityContributorsStatus");
  if (status) {
    const tidy = () => {
      if (!/could not load/i.test(status.textContent)) return;
      document.querySelectorAll(".community-marquee, .community-marquee-toolbar").forEach((el) => { el.hidden = true; });
    };
    new MutationObserver(tidy).observe(status, { childList: true, subtree: true, characterData: true });
    tidy();
  }

  const workspace = document.getElementById("workspace");
  const editor = document.getElementById("codeEditor");
  if (!workspace || !editor) return;
  const box = document.createElement("details");
  box.className = "trace-box";
  box.innerHTML = '<summary>Got an error message? Translate it</summary><textarea rows="4" aria-label="Stack trace" placeholder="Paste the stack trace here"></textarea><button type="button">Translate error</button><p role="status"></p>';
  workspace.before(box);
  const [input, button, out] = ["textarea", "button", "p"].map((s) => box.querySelector(s));
  button.addEventListener("click", () => {
    if (!input.value.trim()) { out.textContent = "Paste an error message first."; return; }
    const { line, hint } = translate(input.value);
    const lines = editor.value.split("\n");
    const inRange = line && line <= lines.length && editor.value;
    out.textContent = (line ? `Line ${line}: ` : "") + hint;
    if (inRange) {
      const start = lines.slice(0, line - 1).join("\n").length + (line > 1 ? 1 : 0);
      editor.focus();
      editor.setSelectionRange(start, start + lines[line - 1].length);
    }
  });
})(typeof window !== "undefined" ? window : globalThis);
