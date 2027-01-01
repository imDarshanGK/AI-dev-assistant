/* Fix Lab: run, understand, fix, prove. Code runs in a Web Worker in the browser. */
const $ = (id) => document.getElementById(id);
const samples = {
  py: "def average(numbers):\n    return sum(numbers) / len(numbers)\n\nprint(average([2, 4, 6]))\nprint(average([]))\n",
  js: "const user = { name: 'Asha' };\nconsole.log(user.name);\nconsole.log(user.address.city);\n",
};
const workerSource = `
onmessage = async ({ data }) => {
  const out = [];
  const log = (...a) => { if (out.length < 500) out.push(a.map((v) => typeof v === "string" ? v : JSON.stringify(v)).join(" ")); };
  try {
    if (data.lang === "py") {
      importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");
      const py = await loadPyodide();
      py.setStdout({ batched: log }); py.setStderr({ batched: log });
      postMessage({ ready: true });
      await py.runPythonAsync(data.code);
    } else {
      console.log = console.info = console.warn = console.error = log;
      postMessage({ ready: true });
      (0, eval)(data.code + "\\n//# sourceURL=main.js");
      await new Promise((r) => setTimeout(r, 100));
    }
    postMessage({ out: out.join("\\n") });
  } catch (e) {
    const where = data.lang === "js" ? (String(e.stack).match(/main\\.js:\\d+/) || [""])[0] : "";
    postMessage({ out: out.join("\\n"), error: String(data.lang === "py" ? e.message : e + " " + where) });
  }
};`;
let worker, timer, failedCode = null, errorLine = null;
const code = $("code");

function finish() {
  clearTimeout(timer);
  if (worker) worker.terminate();
  worker = null;
  $("run").disabled = false;
  $("stop").disabled = true;
}
function verdict(text, kind) {
  $("verdict").textContent = text;
  $("verdict").className = kind || "";
}
function show({ out, error }) {
  // Hide the Python runtime frames so only the person's own lines show.
  if (error) error = error.replace(/(Traceback[^\n]*\n)[\s\S]*?(?= {2}File "<exec>")/, "$1");
  finish();
  const expected = $("expected").value.trim();
  const wrong = !error && expected && out.trim() !== expected;
  $("output").textContent = [out, error].filter(Boolean).join("\n") || "(no output)";
  $("help").hidden = !error;
  $("changes").hidden = true;
  if (error) {
    const { line, hint } = QX.translate(error);
    errorLine = line;
    $("hint").textContent = (line ? `Line ${line}: ` : "") + hint;
    $("jump").hidden = !line;
  }
  if (error || wrong) {
    failedCode = code.value;
    verdict(error ? "Failed with an error." : "Ran, but the output is not what you expected.", "fail");
    return;
  }
  verdict(expected ? "Passed: output matches." : "Ran without errors.", "pass");
  if (failedCode !== null && failedCode !== code.value) {
    $("diff").textContent = QX.diff(failedCode, code.value).map((r) => r.join("")).join("\n");
    $("changes").hidden = false;
  }
}
function run() {
  if (worker) return;
  const url = URL.createObjectURL(new Blob([workerSource], { type: "text/javascript" }));
  worker = new Worker(url);
  URL.revokeObjectURL(url);
  $("run").disabled = true;
  $("stop").disabled = false;
  verdict($("lang").value === "py" ? "Loading Python (the first time takes longer)…" : "Running…");
  const stopAfter = (ms, message) => { clearTimeout(timer); timer = setTimeout(() => { finish(); verdict(message, "fail"); }, ms); };
  stopAfter(60000, "Python did not load. Check your connection.");
  worker.onmessage = ({ data }) => data.ready ? stopAfter(8000, "Stopped after 8 seconds. Look for a loop that never ends.") : show(data);
  worker.onerror = () => { finish(); verdict("The code could not be run.", "fail"); };
  worker.postMessage({ lang: $("lang").value, code: code.value });
}
$("run").onclick = run;
$("stop").onclick = () => { finish(); verdict("Stopped."); };
$("jump").onclick = () => {
  const lines = code.value.split("\n");
  const start = lines.slice(0, errorLine - 1).join("\n").length + (errorLine > 1 ? 1 : 0);
  code.focus();
  code.setSelectionRange(start, start + (lines[errorLine - 1] || "").length);
};
$("lang").onchange = () => { finish(); code.value = samples[$("lang").value]; failedCode = null; $("help").hidden = $("changes").hidden = true; $("output").textContent = ""; verdict("Run your code to start."); };
document.onkeydown = (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") run(); };
code.value = samples.py;
