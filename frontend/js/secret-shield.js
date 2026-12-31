/* Secret Shield: finds credentials in the editor, in the browser, before analysis. */
(function (root) {
  const RULES = [
    ["AWS access key", /\bAKIA[0-9A-Z]{16}\b/g],
    ["GitHub token", /\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,})\b/g],
    ["API secret key", /\bsk-[A-Za-z0-9_-]{20,}/g],
    ["Google API key", /\bAIza[0-9A-Za-z_-]{35}/g],
    ["Private key", /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g],
    ["Hard-coded password", /(?<=\b(?:password|passwd|secret|api_key|apikey|token)\s*[:=]\s*(["']))(?!REDACTED)[^"'\n]{6,}(?=\1)/gi],
  ];
  const scan = (code) => RULES.flatMap(([name, re]) =>
    [...code.matchAll(re)].map((m) => ({ name, line: code.slice(0, m.index).split("\n").length })));
  const redact = (code) => RULES.reduce((out, [, re]) => out.replace(re, "REDACTED"), code);
  Object.assign((root.QX = root.QX || {}), { scan, redact });
  if (typeof module !== "undefined") module.exports = { scan, redact };
  if (!root.document) return;

  const editor = document.getElementById("codeEditor");
  const button = document.getElementById("analyzeBtn");
  if (!editor || !button) return;
  const box = document.createElement("div");
  box.className = "secret-shield";
  box.setAttribute("role", "alert");
  box.hidden = true;
  const text = document.createElement("p");
  const fix = document.createElement("button");
  fix.type = "button";
  fix.textContent = "Redact secrets";
  box.append(text, fix);
  button.parentElement.before(box);

  let allowed = null;
  const update = () => {
    const found = scan(editor.value);
    box.hidden = !found.length;
    text.textContent = found.length
      ? `Possible secrets: ${found.map((f) => `${f.name} (line ${f.line})`).join(", ")}. Redact them, or run again to send as is.`
      : "";
    return found.length;
  };
  const guard = (e) => {
    if (update() && allowed !== editor.value) {
      allowed = editor.value;
      e.preventDefault();
      e.stopImmediatePropagation();
      box.scrollIntoView({ block: "nearest" });
    }
  };
  editor.addEventListener("input", update);
  root.addEventListener("click", (e) => { if (button.contains(e.target)) guard(e); }, true);
  root.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") guard(e); }, true);
  fix.addEventListener("click", () => {
    editor.value = redact(editor.value);
    editor.dispatchEvent(new Event("input", { bubbles: true }));
  });
})(typeof window !== "undefined" ? window : globalThis);
