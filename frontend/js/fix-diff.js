/* Before and after: keep a snapshot of the editor, then see exactly which lines changed. */
(function (root) {
  function diff(a, b) {
    const x = a.split("\n"), y = b.split("\n");
    const t = Array.from({ length: x.length + 1 }, () => new Array(y.length + 1).fill(0));
    for (let i = x.length - 1; i >= 0; i--)
      for (let j = y.length - 1; j >= 0; j--)
        t[i][j] = x[i] === y[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
    const out = [];
    let i = 0, j = 0;
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) { out.push(["  ", x[i]]); i++; j++; }
      else if (i < x.length && (j >= y.length || t[i + 1][j] >= t[i][j + 1])) out.push(["- ", x[i++]]);
      else out.push(["+ ", y[j++]]);
    }
    return out;
  }
  Object.assign((root.QX = root.QX || {}), { diff });
  if (typeof module !== "undefined") module.exports = { diff };
  if (!root.document) return;

  const workspace = document.getElementById("workspace");
  const editor = document.getElementById("codeEditor");
  if (!workspace || !editor) return;
  const box = document.createElement("details");
  box.className = "trace-box";
  box.innerHTML = '<summary>Fixing something? Compare before and after</summary><button type="button">Save current code</button> <button type="button">Show changes</button><p role="status"></p><pre hidden></pre>';
  workspace.before(box);
  const [save, show] = box.querySelectorAll("button");
  const out = box.querySelector("p"), pre = box.querySelector("pre");
  let saved = null;
  save.addEventListener("click", () => {
    saved = editor.value;
    pre.hidden = true;
    out.textContent = "Saved. Edit your code, then select Show changes.";
  });
  show.addEventListener("click", () => {
    pre.hidden = true;
    if (saved === null) { out.textContent = "Save the current code first."; return; }
    if (saved === editor.value) { out.textContent = "No changes since you saved."; return; }
    if (Math.max(saved.split("\n").length, editor.value.split("\n").length) > 2000) { out.textContent = "Compare works up to 2,000 lines."; return; }
    pre.replaceChildren(...diff(saved, editor.value).map(([mark, line]) => {
      const row = document.createElement("div");
      row.className = mark === "+ " ? "add" : mark === "- " ? "del" : "";
      row.textContent = mark + line;
      return row;
    }));
    pre.hidden = false;
    out.textContent = "";
  });

  const status = document.getElementById("communityContributorsStatus");
  if (status) {
    const fallback = () => {
      if (!/could not load/i.test(status.textContent) || document.getElementById("contribImage")) return;
      const img = new Image();
      img.id = "contribImage";
      img.alt = "Project contributors";
      img.style.cssText = "display:block;max-width:100%;margin:16px auto";
      img.onload = () => { status.textContent = "Contributors to this project"; status.style.color = "var(--text)"; status.after(img); };
      img.src = "https://contrib.rocks/image?repo=imDarshanGK/AI-dev-assistant";
    };
    new MutationObserver(fallback).observe(status, { childList: true, subtree: true, characterData: true });
    fallback();
  }
})(typeof window !== "undefined" ? window : globalThis);
