# AST Analyzer Service — Edge Case Reference

This document maps the known edge cases, input/output contracts, limits, and failure modes in the Python AST analyzer to the exact code that implements them. It is intended for contributors extending `ast_analyzer.py`, `code_assistant.py`, or the `/analyze/`, `/debugging/`, and `/analyze/stream` endpoints.

**Source:** [`backend/app/services/ast_analyzer.py`](../backend/app/services/ast_analyzer.py)
**Callers:** [`backend/app/services/code_assistant.py`](../backend/app/services/code_assistant.py) (`run_bug_detection`, lines `1239-1289`, via `_run_python_analyzer`, lines `1222-1236`)
**Related:** [Code Assistant edge cases](CODE_ASSISTANT_EDGE_CASES.md) · [Line Utils edge cases](LINE_UTILS_EDGE_CASES.md) · [LLM Analysis edge cases](LLM_ANALYSIS_EDGE_CASES.md)

---

## Entry Points & Contracts

`ast_analyzer.py` exposes two synchronous Python-only analyzers that share `_parse_source()` (`ast_analyzer.py:265-287`) and `_unreachable_statements()` (`ast_analyzer.py:322-335`), but differ in their rules, error handling, and output shapes:

| Aspect | `analyze_python_ast(code: str)` (`290-312`) | `analyze(source: str)` (`501-511`) |
| --- | --- | --- |
| **Rules run** | `Mutable Default Argument`, `Bare Except`, `Eval Usage`, `Exec Usage`, `Builtin Shadowing`, `Unreachable Code`, `Syntax Error` | `Unreachable Code`, `Unused Import`, `Unused Argument`, `Too Many Returns`, `Deep Nesting` |
| **On `SyntaxError`** | Catches `SyntaxError` and returns a single issue (`type: "Syntax Error"`, `severity: "error"`, `line: exc.lineno or 1`) | Does **not** catch `SyntaxError` — exception propagates out of `_parse_source()` |
| **On empty string `""`** | Returns `[]` | Returns `[]` |
| **Ordering** | Explicit-stack pre-order (`PythonASTAnalyzer.visit`, `112-126`) | Grouped per detector pass, then sorted by `issue["line"]` (`510`) |
| **Optional keys** | Omits `snippet` and `code_context` | Includes `snippet` (stripped, capped at 120 chars via `_get_snippet`, `315-319`) and `code_context: ""` |

### Issue Dictionary Shape

Every issue is built by `_issue()` (`88-105`):

```python
{
    "type": str,         # e.g. "Eval Usage", "Deep Nesting"
    "description": str,
    "suggestion": str,
    "severity": str,     # "error" | "warning" | "info"
    "line": int,         # 1-based line number
    # Present only when snippet is not None (i.e., from analyze()):
    "snippet": str,      # lines[line - 1].strip()[:120], or "" if out of range
    "code_context": "",  # always empty string from ast_analyzer.py
}
```

### How `code_assistant.run_bug_detection()` Calls Both

- Only runs either analyzer when `language == "Python"` (exact, case-sensitive match; `code_assistant.py:1255`, `1285`).
- `analyze_python_ast` runs **before** the regex rules (`1255-1257`), passing `lines` and `code` to `_record_issue()`, which adds `code_snippet` and `code_context` (`1211-1218`).
- `analyze` runs **after** the regex rules (`1285-1287`), calling `_record_issue()` **without** `lines`/`code`, so its issues keep `snippet` and `code_context: ""` instead of `code_snippet`.
- `_record_issue()` deduplicates globally by `f"{issue['type']}:{issue['line']}"` (`1207-1209`). Because both passes run `_unreachable_statements()`, `Unreachable Code` issues on the same line collapse to the `analyze_python_ast` entry first.
- `_run_python_analyzer()` (`1222-1236`) swallows `(SyntaxError, RecursionError, MemoryError, ValueError)` and returns `[]`. Any other exception is logged with `python_ast_analysis_failed analyzer=<name>` and also returns `[]` so regex findings still survive instead of returning HTTP 500.

---

## Configuration & Environment Constraints

- **Python version requirement (3.10+):** `detect_unused_imports()` reads `alias.lineno` on `ast.Import` nodes (`361`). `ast.alias.lineno` was added in Python **3.10**; on Python **3.9**, calling `analyze()` on any source containing an `import` statement raises `AttributeError: 'alias' object has no attribute 'lineno'`. When invoked through `_run_python_analyzer()`, that error is logged and `analyze()` returns `[]`.
- **No runtime configuration knobs:** Rule thresholds (`>= 4` returns, `> 3` nesting depth, `120`-character snippet cap, and the 73-name `_PYTHON_BUILTINS` set) are hard-coded constants inside `ast_analyzer.py`. There are no environment variables or request options to toggle individual AST rules or adjust thresholds.
- **Standard library only:** Uses only `ast`, `io`, and `tokenize` (imported lazily inside `_split_top_level_statements()`, `210-211`).

---

## Edge Cases by Category

### Parsing & Fallback (`_parse_source`, `_split_top_level_statements`)

- **Whole-file fallback triggers only on `(RecursionError, MemoryError, ValueError)`.**
  - *Behavior:* `_parse_source()` (`265-287`) tries `ast.parse(source)` first. A `SyntaxError` is **never** caught there — it propagates directly.
  - *Impact:* Invalid Python fails the whole file in `analyze_python_ast` (single `Syntax Error` issue) and raises in `analyze()` (silently turned into `[]` by `_run_python_analyzer`).

- **Null bytes (`\x00`) trigger the chunked fallback.**
  - *Behavior:* `ast.parse()` raises `ValueError` for source containing null bytes. `_parse_source()` falls back to `_split_top_level_statements()` (`200-262`), skipping chunks that fail to parse and shifting surviving chunks' line numbers back with `ast.increment_lineno(tree, start_line - 1)` (`284`).
  - *Demonstrated:* `"a = 1\x00\neval(x)"` skips chunk 1 and still reports `("Eval Usage", line 2)` from `analyze_python_ast`.

- **Tokenizer failures silently return zero issues in fallback mode.**
  - *Behavior:* If `tokenize.generate_tokens()` raises `(tokenize.TokenError, SyntaxError, IndentationError)` inside `_split_top_level_statements()` (`215-218`), it returns `[]`, so `_parse_source()` returns `[]`.
  - *Example:* Deeply nested/unparseable code combined with an unclosed string literal yields no findings rather than raising.

- **Syntax errors inside a fallback chunk are skipped individually, unless chunk 1 parses as a `SyntaxError` directly.**
  - *Behavior:* During chunked parsing (`278-286`), chunks that raise `(SyntaxError, RecursionError, MemoryError, ValueError)` are skipped with `continue` so findings in later top-level statements are still reported. If a `SyntaxError` occurs on the very first `ast.parse(source)` call (no `RecursionError`/`MemoryError`/`ValueError`), chunking never runs.
  - *Demonstrated:* In `"x = " + "-" * 20000 + "1\ndef broken(:\n pass\neval(1)\n"`, `ast.parse` on Python 3.9 raises `SyntaxError` rather than `RecursionError`, returning `[Syntax Error line 2]` without reaching `eval(1)`. On Python versions where excessive unary minus triggers `RecursionError`, the fallback skips the broken chunk and still reports valid statements.

- **Chunking treats `elif`/`else`/`except`/`finally` as continuations.**
  - *Behavior:* `_split_top_level_statements()` tracks bracket depth (`()[]{}`) and indentation depth (`224-256`). At a `NEWLINE` with `depth == 0` and `indent == 0`, it peeks past `NL`, `COMMENT`, and `DEDENT` tokens to avoid splitting compound statements before `INDENT` or continuation keywords (`elif`, `else`, `except`, `finally`).

- **Explicit-stack traversal avoids recursion crashes on long expression chains.**
  - *Behavior:* `PythonASTAnalyzer.visit()` (`112-126`), `_count_returns_shallow()` (`429-446`), and `detect_deep_nesting()` (`473-498`) all use explicit Python lists instead of recursion, so deep chains like `1 + 1 + ...` (3,000 terms), `root.child...` (2,000 attrs), or `root[0]...` (3,000 subscripts) do not hit `RecursionError` once parsed.

---

### `PythonASTAnalyzer` Rules (`analyze_python_ast`)

- **Mutable Default Argument (`172-185`)**
  - *Only literal containers are detected:* `_MUTABLE_TYPES = (ast.List, ast.Dict, ast.Set)` (`85`). Calls such as `def f(x=set()):`, `def f(x=list()):`, or `def f(x=dict()):` are `ast.Call` nodes and are **not** flagged.
  - *One warning per function:* The loop breaks after the first mutable default (`185`), even if multiple parameters use mutable defaults (e.g., `def f(a=[], b={}): pass` reports one issue on line 1).
  - *Covers `async def` and keyword-only defaults:* Checks `node.args.defaults + node.args.kw_defaults` (`173`) and aliases `visit_AsyncFunctionDef = visit_FunctionDef` (`131`).
  - *Line number:* Reported on `node.lineno` (the `def` line), not the default expression's line for multi-line signatures.

- **Bare Except (`133-143`)**
  - Triggers only when `node.type is None` (`except:`). `except BaseException:` and `except Exception:` are not flagged.

- **Eval / Exec Usage (`145-157`)**
  - *Direct `ast.Name` calls only:* Checks `isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec")` (`146`).
  - *Not flagged:* Attribute calls such as `builtins.eval(x)`, `ast.literal_eval("1")`, or aliased references (`fn = eval; fn(x)`).
  - *Severity:* `"error"` (the only rule besides `Syntax Error` with `"error"` severity).

- **Builtin Shadowing (`159-170`)**
  - *Fixed list of 73 names:* Defined in `_PYTHON_BUILTINS` (`7-83`).
  - *`ast.Assign` bare targets only:* **Misses** annotated assignments (`list: int = 1`), walrus expressions (`(id := 2)`), `for` loop targets (`for len in []:`), tuple/list unpacking (`a, list = 1, 2`), function definitions (`def list():`), and class definitions (`class dict:`).
  - *Multi-target assignments:* `list = dict = []` emits one warning per shadowed target name on the same line (both line 1).

- **Unreachable Code (`187-197`, `_unreachable_statements` `322-335`)**
  - *Terminal nodes:* Only `(ast.Return, ast.Raise, ast.Break, ast.Continue)` (`324`). Calls such as `sys.exit()` or `os._exit()` are not treated as terminal.
  - *Checks every list-of-statements field:* Iterates all `ast.iter_fields(node)` whose value is a list of `ast.stmt` (`325-329`), so dead statements inside `if`, `elif`, `else`, `for`, `while`, `try`, `except`, and `finally` blocks are all caught.
  - *One issue per dead statement:* Two statements after `return` on line 2 emit two separate warnings (lines 3 and 4), both referencing `term.lineno == 2`.
  - *Source-order interaction:* Because `PythonASTAnalyzer.visit()` calls `self._check_unreachable(node)` right after handling `node` and before pushing children (`125-126`), a function's `Unreachable Code` issue can appear **before** findings inside earlier lines of that function's body (e.g., line 8 before lines 3–6; see `test_visitor_reports_findings_in_source_order` in `backend/tests/test_python_ast_crashes.py`).

---

### `analyze()` Rules

- **Unused Import (`353-392`)**
  - *Star imports skipped:* `from mod import *` is ignored (`364-365`).
  - *Global name matching:* Collects all `ast.Name.id` and the root identifier of `ast.Attribute` chains across the entire module (`369-378`). A local variable or attribute base sharing the imported name anywhere in the file marks the import as "used", masking an actually unused import.
  - *Dotted imports:* `import os.path` tracks bound name `"os"` (`360`), matching `os.getcwd()` as well as `os.path.join(...)`.
  - *Python 3.9 incompatibility:* Uses `alias.lineno` (`361`), which raises `AttributeError` on Python `< 3.10`.

- **Unused Argument (`395-426`)**
  - *Skipped parameters:* `self`, `cls`, any parameter starting with `_` (`405`), and variadic `*args` / `**kwargs` (not included in `args + posonlyargs + kwonlyargs`, `403-404`).
  - *Body-only name scan:* Scans `ast.Name` nodes inside `ast.Module(body=node.body, type_ignores=[])` (`408-411`). References in type annotations, default expressions, or decorators do **not** count as usage — `def f(x: int) -> int: return 1` flags `x`.
  - *Includes nested scopes:* A reference to `x` inside a nested function, lambda, or comprehension marks the outer parameter `x` as used even if the nested scope shadows `x`.

- **Too Many Returns (`429-470`)**
  - *Threshold:* Inclusive `count >= 4` (`458`, severity `"info"`). Three returns do not warn; four do.
  - *Shallow function boundary:* `_count_returns_shallow()` skips nested `ast.FunctionDef` and `ast.AsyncFunctionDef` bodies (`442-443`), so inner function returns do not count toward the outer function.
  - *Counts all `try`/`except`/`else`/`finally` returns:* Each `return` inside those clauses increments the count (`440-441`).
  - *Plain-value AST fields handled safely:* Iterates `ast.iter_child_nodes(node)` (`445`) rather than raw list fields, avoiding crashes on `global`/`nonlocal` name strings, `{**mapping}` `None` keys, keyword-only lambdas, and `match` patterns.

- **Deep Nesting (`473-498`)**
  - *Threshold:* `depth > 3` (`484`, severity `"warning"`). Depth 3 is clean; depth 4 and deeper emit one warning per offending node.
  - *Counted node types:* Only `(ast.If, ast.For, ast.While, ast.With, ast.Try)` (`475`). Does **not** count `ast.AsyncFor`, `ast.AsyncWith`, `ast.Match`, `ast.TryStar` (Python 3.11+ `except*`), or nested `def`/`class`.
  - **`elif` chains increment depth:** Python parses each `elif` as a nested `ast.If` inside the preceding `If.orelse` list, so a flat `if` / `elif` / `elif` / `elif` chain reaches depth `4` and triggers a `Deep Nesting` warning on the fourth branch.

---

## Verification Tests

Related test suites:

- `backend/tests/test_ast_analyzer.py` (48 tests) — covers all rules, line numbers, exact boundaries, issue shapes, and shared unreachable-code logic with `code_assistant.run_bug_detection()`.
- `backend/tests/test_python_ast_crashes.py` (10 tests) — covers plain-value AST fields (`global`, `nonlocal`, `{**a, **b}`, keyword-only `lambda`, `match`), long expression chains, parser-limit inputs, endpoint status codes (`/debugging/`, `/analyze/`, `/analyze/stream`), source ordering, and `_run_python_analyzer` exception logging.

Run locally from `backend/`:

```bash
pytest tests/test_ast_analyzer.py tests/test_python_ast_crashes.py -v
```
