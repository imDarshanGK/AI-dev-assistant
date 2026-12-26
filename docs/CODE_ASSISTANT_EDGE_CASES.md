# Code Assistant Service — Edge Case Reference

This document maps the known edge cases in the rule-based analysis engine to the exact code that handles them. It is intended for contributors extending `/analyze/`, `/debugging/`, `/suggestions/`, `/explanation/`, or the chat fallback, and for client implementors who need to know why a result is missing or surprising.

**Routes:** `POST /analyze/`, `POST /analyze/stream`, `GET /analyze/stream`, `POST /analyze/zip/`, `POST /debugging/`, `POST /suggestions/`, `POST /explanation/`, `POST /chat`, `POST /chat/message`
**Source:** [`backend/app/services/code_assistant.py`](../backend/app/services/code_assistant.py), with [`line_utils.py`](../backend/app/services/line_utils.py), [`ast_analyzer.py`](../backend/app/services/ast_analyzer.py), and [`llm_analysis.py`](../backend/app/services/llm_analysis.py)
**Related:** [Line Utils edge cases](LINE_UTILS_EDGE_CASES.md) · [LLM Analysis edge cases](LLM_ANALYSIS_EDGE_CASES.md)

---

## Protocol

`code_assistant.py` is a deterministic, synchronous rule engine. Every router follows the same shape: `detect_language(code, hint)` → one or more of `run_explanation`, `run_bug_detection`, `run_suggestions` → JSON. `hybrid_analysis()` wraps the same pipeline and optionally layers structured LLM output on top; the LLM never changes the bug list.

The language name that flows between functions is a title-cased key (`"Python"`, `"JavaScript"`, `"C++"`, …) or the literal `"Unknown"`. It is not an enum, and several functions accept it but ignore it.

---

## Edge Cases by Category

### Language Detection (`detect_language`)

- **Scores count distinct signature families, not matches.**
  - *Behavior:* `detect_language` iterates `LANG_SIGNATURES` (`code_assistant.py:22-95`) and adds `1` per pattern that matches anywhere with `re.search` (`98-134`). A file with one `def` and a file with fifty `def`s score the same for Python.
  - *Impact:* scores are capped at the number of signatures per language, so a large body of one language can be outranked by a handful of incidental tokens from another.

- **Signatures are unanchored and bleed across languages.**
  - *Behavior:* Python's `#.*` (`30`) matches `#include`, shebangs, and CSS hex colors; `:\s*$` (`27`) matches YAML/JSON keys and object labels; `print(` and `import` are shared with Swift, Kotlin, and Java. JavaScript's `const|let|var` also appears in Kotlin, Java 10, and C#.
  - *Demonstrated:* a C++ file gets a Python point for `#include`, and a stylesheet gets one for `#fff`; neither changes the winner when the real signatures are present, but both can change a close call.

- **Tie-breaking is dictionary order.**
  - *Behavior:* `max(scores, key=scores.get)` (`133`) returns the first maximum in insertion order: Python, JavaScript, TypeScript, Java, C++, Swift, PHP, Rust, Kotlin (`126`).
  - *Impact:* a snippet that matches Python and Swift equally is reported as Python; adding a new key to `LANG_SIGNATURES` changes tie behavior for every caller.

- **The hint is a preference, not an override.**
  - *Behavior:* when the top score is greater than zero, the hint wins only if `hint_score >= best_score - 1` (`144-154`). A hint that trails by two or more points is rejected.
  - *Demonstrated:* hint `python` on `#include <iostream>` + `std::` + `int main(` detects C++; hint `typescript` on plain JS (`const` + `=>`, TS score `0`) detects JavaScript.
  - *Impact:* a user-selected language in the UI can be silently overridden by the code, which is intentional but surprising when the selection is wrong.

- **`"Unknown"` is a real state.**
  - *Behavior:* no matching signatures plus no valid hint returns `"Unknown"` (`136-142`). `run_bug_detection` then matches no rules because no `BugPattern` declares `["All"]` — the `"All"` branch at `1000` is never exercised today. `run_suggestions` still emits language-agnostic advice (documentation, tests, and magic numbers when present), and `run_explanation` renders `Written in **Unknown**`.
  - *Behavior:* hint normalization is a fixed map (`106-124`), so `"c"`, `"go"`, `"ruby"`, and `"csharp"` are silently ignored instead of raising.

---

### Complexity Scoring (`calculate_cyclomatic_complexity`, `estimate_complexity`)

- **Cyclomatic complexity is language-blind.**
  - *Behavior:* `language` is accepted but never read (`173`). `_DECISION_RE` (`161-164`) counts `if|elif|else|for|while|and|or|case|catch|except` plus `?` when it is not `??`, `?.`, or `?:`.
  - *Impact:* comments and string literals are counted; `else`, `and`, and `or` inflate the score relative to textbook McCabe; `switch` and `try` are not counted. A file with many boolean operators can score "High" without any branching.

- **The risk bands are inclusive and start at 1.**
  - *Behavior:* `score = matches + 1` (`188`); `<= 5` Simple, `<= 10` Moderate, `<= 20` High, otherwise Very High (`166-192`). Four decision keywords score `5`/Simple; five score `6`/Moderate.

- **`estimate_complexity` has non-obvious fall-throughs.**
  - *Behavior:* blank lines and lines whose stripped form starts with `#` are ignored (`206-210`), but `//`, `/*`, `--`, and docstrings are counted as code. Branches (`212-214`) include `else` and `try`; functions (`215`) count `def|function|func|fn` but not arrows or lambdas.
  - *Demonstrated:* a 21-line file with 11 branches is Advanced; a 200-line file with 100 branches is still Advanced; a file over 200 lines is Expert regardless of branch count; a 5-line file with 4 branches is Intermediate.
  - *Impact:* "Beginner" is a conjunction (`n <= 20 and branches <= 3 and funcs <= 2`), but the later bands apply the branch cap only once and never apply a lower bound.

---

### Bug Detection (`run_bug_detection`)

- **Python AST runs before regex, and both can report.**
  - *Behavior:* `analyze_python_ast` runs first (`985-997`) and returns a `Syntax Error` issue instead of raising on invalid Python. The 66 regex rules then scan the same text (`999-1054`), and a second `ast_analyze` pass runs at `1056-1064` with `SyntaxError` swallowed.
  - *Impact:* invalid Python can produce the AST syntax error plus regex hits; valid Python can produce both AST and regex issues for the same line, subject to deduplication.

- **Deduplication is `type:line`, globally.**
  - *Behavior:* the `seen` keys are `f"{name}:{line}"` (`987`, `1009`, `1022`, `1032`, `1060`). Two different checks that share a name on one line collapse to the first; one check can only fire once per line.
  - *Demonstrated:* `x = a / b` and `y = c / d` on one line produce one `ZeroDivisionError`, not two.

- **Every regex runs with `re.IGNORECASE` on every language.**
  - *Behavior:* the per-line scan (`1029-1031`) uses `re.IGNORECASE`; the full-source scan (`1019-1027`) uses `re.MULTILINE | re.IGNORECASE`.
  - *Impact:* case-sensitive languages get case-insensitive false positives (`TYPEOF X ==`, `Eval(`), and commented-out code is still scanned by most rules. Only rules marked `code_only` (`== Instead of ===` and `Memory Leak`) skip comments and string contents.

- **`languages` matching is exact, and `"All"` is unused.**
  - *Behavior:* `if language not in bp.languages and "All" not in bp.languages` (`1000`). No `BugPattern` currently sets `["All"]`, so `"Unknown"` yields zero regex issues. Calling `run_bug_detection` directly with lowercase `"python"` also yields zero.

- **The multiline heuristic is a substring test, not a regex property.**
  - *Behavior:* `_is_multiline_pattern` (`831-840`) switches a rule to full-source mode when the pattern text contains `\n`, `[\s\S]`, `[\d\D]`, or `[\w\W]`. Full-source mode uses `MULTILINE | IGNORECASE` but not `DOTALL`.
  - *Demonstrated:* a pattern that relies on `(?s)` without one of those tokens is still run per line and may never match; a per-line pattern containing `[^"\n]` is switched to full-source even though it only excludes newlines.
  - *Impact:* for full-source matches the reported line is `match.start()` (`1021`) — the start of the whole match, not the offending token. A multi-line `class ... \n ...` rule reports the `class` line.

- **Detector rules ignore their `pattern`.**
  - *Behavior:* `if bp.detector:` (`1005`) dispatches to `_BUG_DETECTORS` and never evaluates the regex. `Async Await Without Try Catch` declares `r"await\s+\w+\("` (`430-438`) but flags every `await` token, including `await promise`, `await (x)`, and `await obj.method()`.
  - *Behavior:* if `bp.detector` names an unregistered detector, the guard falls through to the normal multiline/per-line path, so the rule is not dead but behaves differently than its `pattern` suggests.

- **Line numbers mix `splitlines()` and `count("\n")`.**
  - *Behavior:* snippets come from `code.splitlines()` (`981`) and `_build_issue` (`955-966`), while full-source and token detectors compute lines via `code[:pos].count("\n")` (`946`, `1021`).
  - *Impact:* for the exotic separators documented in [Line Utils](LINE_UTILS_EDGE_CASES.md) (`\v`, `\f`, `\x85`, `U+2028`, `U+2029`) the two disagree, so the wrong snippet can be attached to an otherwise correct detection.

---

### JavaScript Tokenizer and `await` Detector (`_iter_js_tokens`, `_await_lines_outside_try`)

- **Template literals are skipped wholesale.**
  - *Behavior:* `_iter_js_tokens` (`870-880`) jumps from backtick to backtick, so `${...}` interpolations are never tokenized. `await` inside `` `${await foo()}` `` is invisible to the detector, and braces inside an interpolation cannot unbalance `_matching_brace`.

- **Regex literals are not recognized.**
  - *Behavior:* `/` is punctuation unless it starts `//` or `/*` (`860-868`). A brace inside a regex literal (for example `/a{2}/`) is emitted as a real brace, which can corrupt the try/catch span.

- **`try` is handled only when `catch` immediately follows the body.**
  - *Behavior:* `_await_lines_outside_try` (`925-938`) records a handled span only when the token after the closing `}` is `catch`. `try { ... } finally { ... }` is not handled, and `await` inside a `catch` body is outside every span, so it is reported. A `try` with a non-brace body is skipped.

- **Brace matching is depth-only.**
  - *Behavior:* `_matching_brace` (`898-911`) counts `{` and `}` only; parentheses, brackets, template literals, and regex literals are not balanced. A stray brace can make the recorded span start or end in the wrong place.

---

### Dependency Extraction (`_extract_dependencies`)

- **Python captures one name per statement.**
  - *Behavior:* `^\s*(?:import|from)\s+([\w]+)` (`1072`) takes the first identifier: `import a, b` → `a`; `import pkg.sub` → `pkg`; `from .x import y` → no match; `import __future__` is reported because `__future__` is not in `_STDLIB_BY_LANG` (`1087-1112`).

- **JS/TS path handling.**
  - *Behavior:* specifiers starting with `.` or `/` are excluded; subpaths are reduced to the package root by `_npm_package_name` (`1149-1157`): `dotenv/config` → `dotenv`, `@scope/pkg/sub` → `@scope/pkg`. `node:fs` is **not** filtered because the stdlib set contains `fs`, not `node:fs`.

- **TypeScript has no `require()` branch.**
  - *Behavior:* `_DEP_PATTERNS["TypeScript"]` (`1078-1081`) handles only `import`/`export`. A TS file that uses `require('x')` reports nothing for that import, while the same file analyzed as JavaScript does.

- **Java reports package roots.**
  - *Behavior:* `import\s+([\w]+)\.` (`1082`) captures `com` from `import com.foo.Bar`, and the stdlib set filters only `java`, `javax`, and `sun`. The reported "dependency" is a package root, not an artifact name.

- **PHP and Rust specifics.**
  - *Behavior:* PHP matches `require`/`require_once` only (`1083`), not `include`; `require 'vendor/autoload.php'` is reported as `vendor/autoload.php`. Rust matches `extern crate` or `use x::` (`1084`); `use crate::`, `use self::`, and `use super::` are reported because those roots are not in the stdlib set.

- **C++, Swift, and Kotlin return an empty list.**
  - *Behavior:* there is no entry in `_DEP_PATTERNS` for them, so `#include` and equivalent imports are never parsed.

- **Imports in comments and strings count.**
  - *Behavior:* the regexes scan the raw text, so a docstring line beginning with `import` is captured.

---

### Suggestions Router (`POST /suggestions/`)

- **Request code is normalized before validation.**
  - *Behavior:* `CodeRequest.validate_code` strips leading and trailing whitespace (`schemas.py:36-44`). Whitespace-only input is rejected; the 50,000-character limit is checked after stripping.

- **The language hint is optional and not schema-validated.**
  - *Behavior:* `language` defaults to `None` (`schemas.py:27-34`). The schema description lists five accepted values, but the detector also recognizes Swift, PHP, Rust, Kotlin, and aliases such as `py`, `js`, `ts`, `cpp`, `c++`, `cxx`, `rs`, `kt`, and `kts` (`code_assistant.py:106-124`). Unsupported hints are not rejected by `CodeRequest`; the detector ignores unrecognized hints.

- **The router passes normalized code and the detected language to the suggestion engine.**
  - *Behavior:* `suggest` calls `detect_language(req.code, req.language)` and then `run_suggestions(req.code, lang)` (`suggestions.py:14-16`). The router does not implement separate language validation or suggestion logic.

---
#### API Request and Response Reference

**Endpoint:** `POST /suggestions/`

**Example request:**

```json
{
  "code": "def divide(a, b):\n    return a / b",
  "language": "python"
}
```

**Example response:**

```json
{
  "suggestions": [
    {
      "category": "error_handling",
      "description": "Consider handling division by zero.",
      "priority": "high"
    }
  ],
  "overall_score": 75,
  "grade": "B",
  "next_step": "Add input validation.",
  "dependencies": []
}
```

**Request constraints:**

- `code` is required.
- Empty or whitespace-only code is rejected.
- Leading and trailing whitespace is removed before validation.
- Maximum code length is 50,000 characters after trimming.
- `language` is optional. If omitted, the backend attempts automatic language detection.
- The language hint is not strictly validated against the values listed in the schema. Additional languages and aliases are supported by the detector.
- The request does not accept per-request configuration settings.

**Response structure:**

The endpoint returns a `SuggestionsResponse` containing:

- `suggestions`: List of code improvement suggestions.
- `overall_score`: Code quality score from 0 to 100.
- `grade`: Quality grade (A, B, C, D, or F).
- `next_step`: Recommended next action.
- `dependencies`: Detected dependencies; defaults to an empty list.

Each suggestion contains a category, description, and priority. Line number, line range, code context, and example are optional fields and may be null.

**Grade ranges:**

- A: 90-100
- B: 75-89
- C: 60-74
- D: 45-59
- F: Below 45

**Configuration note:**

Language detection and suggestion generation are handled internally by the backend. The suggestions endpoint does not expose configuration options in its request body.

**Rate limiting:**

- The `/explanation/`, `/debugging/`, `/suggestions/`, and `/analyze/` endpoints are rate-limited per client IP.
- The default limit is 30 requests per 60 seconds.
- `RATE_LIMIT_PER_MINUTE` controls the request limit. Its default value is `30`.
- The rate-limit window is fixed at 60 seconds.
- Exceeding the limit returns HTTP 429 with a rate-limit error message.




### Suggestion Engine (`run_suggestions`)

- **The documentation check counts marker lines, not coverage.**
  - *Behavior:* `comment_ratio` counts lines whose stripped form starts with `#`, `//`, `/*`, `*`, or `/**` (`1219-1223`). A line starting with `*` includes C/C++ dereferences and markdown bullets; a trailing comment (`x = 1  # note`) does not count.
  - *Behavior:* `find_undocumented_lines` is line-based: every code line with no comment in the previous two lines is "undocumented" (`line_utils.py:126-151`), so the suggestion points at an arbitrary first code line, not an undocumented function.
  - *Demonstrated:* an empty snippet still emits the documentation suggestion (`sample_lines` is empty, `line_number` is `None`, `line_range` is empty), then also emits the tests suggestion.

- **Only the first long function is reported.**
  - *Behavior:* `find_function_lines` recognizes Python `def ...):` without a return annotation, JS `function name` / `name: function` / `() =>`, and Java declarations; C++/Rust/PHP/Swift/Kotlin return an empty list (`line_utils.py:88-123`). The loop breaks after the first function over 40 lines (`1264`).
  - *Impact:* typed Python (`def f(x: int) -> str:`) and arrow functions (`const f = (a) =>`) are never length-checked, and a second long function is never reported.

- **Magic numbers are multi-digit and line-counted.**
  - *Behavior:* `\b(?<![a-zA-Z_])[1-9]\d{1,}(?![a-zA-Z_])\b` (`1269`) requires at least two digits, so `0`, `7`, and `1.5` are not flagged, while `42`, `100`, and `2024` are. It matches comments/strings, ports, and array sizes.
  - *Behavior:* the description says "occurrence(s)" but `len(magic_lines)` is the number of distinct **lines** (`line_utils.py:52-63`), so two numbers on one line count once.

- **Error handling is suppressed by any `try` token.**
  - *Behavior:* `has_try` is `\btry\b` over the whole file (`1207`), including comments and strings, so any mention suppresses the check. `risky_patterns` (`1291-1295`) also match comments and strings. Python only.

- **Type-hint detection is single-line only.**
  - *Behavior:* `def\s+\w+\s*\(([^)]*)\)\s*:` (`1321`) requires the closing `)` and `:` on the same line, so multi-line signatures are skipped. `":" not in d` treats a default string containing `:` as annotated. `func_def_lines` can be empty even when `unhinted` is non-empty, leaving `line_number: None`.

- **Test detection is Python-centric.**
  - *Behavior:* `has_tests` (`1209-1213`) matches `test_`, `def test`, `unittest`, `pytest`, and `#[test]` anywhere, including comments. JS `describe`/`it`/Jest suites are not recognized.

- **Logging detection is substring-based.**
  - *Behavior:* `has_logging` matches `logging` or `logger` anywhere (`1208`), including a comment; a `print(` inside a string or comment counts. Python only.

- **Env validation is suppressed by a mere import.**
  - *Behavior:* `has_validation` matches `dotenv`, `zod`, or `.env` anywhere (`1387`), so importing `dotenv` without validating anything, or mentioning `.env` in a comment, suppresses the suggestion. JS/TS only.

- **The C++ `std::endl` suggestion is file-wide.**
  - *Behavior:* it fires when the file has both `endl` and any `for`/`while` (`1404-1415`); it cannot tell whether the `endl` is inside the loop. The message hedges with "If ...". This suggestion omits `line_number`, `line_range`, and `code_context`, unlike most others.

- **Score and grade are deductions from 100.**
  - *Behavior:* deductions are `15`/`7`/`3` by priority, with `5` for an unknown priority (`1419-1422`); the score clamps to `[0, 100]`; grades are A/B/C/D/F at 90/75/60/40. The `dependencies` list is always included in the response, even when empty (`1446`).

---

### Explanation Engine (`run_explanation`)

- **Function detection is regex-only.**
  - *Behavior:* `def name(`, `function name(`, `name = (...) =>`, and `fn name(` (`1469-1473`). It misses `const f = async () =>`, TS-typed arrows (`(x: number) =>`), `function*`, and class methods, and it can match assignment-shaped code that is not a function.

- **Recursion detection produces false positives.**
  - *Behavior:* `has_recursion` (`1485-1487`) searches `\bname\s*\(` in `code.replace(f"def {name}", "")`. Only Python's `def name` is removed. A JS `function foo(...)` still contains `foo(` in its own definition, so **every named JS function is marked recursive**; Rust `fn foo(` has the same problem. A call on another object (`other.foo()`) also matches.

- **Import count is a match count.**
  - *Behavior:* `imports` (`1477-1481`) counts regex matches, not unique modules: `import a, b` is one; `require(...)` and `include(...)` count even though their alternatives capture nothing; imports in comments and strings count. The key point nevertheless says "Imports N module(s)".

- **Class names and line counts are loose.**
  - *Behavior:* `class` in comments and strings counts as a class (`1475`). `line_count` is `len(code.splitlines())` including blank lines (`1462`, `1526`), while the summary text uses non-blank lines (`1515-1518`).

---

### `debug_code` (test helper)

- **Python only; `language` is ignored.**
  - *Behavior:* always `ast.parse` (`1559`), regardless of the `language` argument. JS/TS constructs typically produce a syntax error.

- **Container lengths are shallow.**
  - *Behavior:* only `name = [..]` and `name = "..."` are tracked (`1574-1583`); tuples, sets, dicts, and bytes are not modeled, and reassigning a name to a non-list/str leaves the old length in place. The check uses `idx >= length or idx < -length` (`1612`), so `[-3]` on a length-3 list is allowed and `[-4]` is flagged.

- **Constant folding is minimal.**
  - *Behavior:* division checks only an immediate `ast.Constant` equal to `0` (`1588-1598`). `False` and `0.0` compare equal to `0`, so `x / False` is flagged, while `x / (1 - 1)` and `x / -0` are not. Type-error checks only constant `str` + constant `int` (`1623-1637`); float/bytes/variables are missed, and `True + "a"` is flagged because `bool` is an `int`.

- **Function-parameter zero detection is call-site only.**
  - *Behavior:* it builds `func_div_params` from `def` bodies (`1639-1649`), then checks positional args of `ast.Call` (`1652-1677`). Keyword args (`f(x=0)`), attribute calls (`obj.f(0)`), default values, and calls across scopes are not detected; duplicate function names resolve to the first definition.

- **It is a test helper, not a routed endpoint.**
  - *Behavior:* `debug_code` is imported only by `backend/tests/`; the API path uses `run_bug_detection` instead.

---

### Chat Fallback (`chat_fallback_reply`)

- **Whitespace-only code is treated as code.**
  - *Behavior:* `code_text = code or ""` (`234`) is truthy for spaces and newlines, so the no-code branch is skipped and the reply says "detected Unknown code with an estimated beginner complexity".

- **Keyword matching is substring-based.**
  - *Behavior:* `"bug" in message.lower()` (`256`) matches `debug` and `buggy`; `"error"` matches `errorless` and `terror`.

- **History assumes a list of strings.**
  - *Behavior:* `" ".join(history[-3:])` (`235`) raises `TypeError` for a non-string entry. Turn boundaries are lost when the last three turns are joined.

- **Level is interpolated verbatim.**
  - *Behavior:* `At {level} level` (`250`); an empty value produces "At  level" and `None` produces "At None level".

---

### Orchestration and Merging (`full_analysis`, `hybrid_analysis`)

- **`full_analysis` is sequential and synchronous.**
  - *Behavior:* detect → explain → debug → suggest (`1694-1718`); `analysis_time_ms` covers only this synchronous work.

- **Hybrid timing excludes the LLM round-trip.**
  - *Behavior:* `hybrid_analysis` calls `full_analysis` first (`1825`), then the LLM (`1831-1842`). `base["analysis_time_ms"]` is never recomputed, so hybrid latency underreports by the model call.

- **The three modes are `rule-based`, `degraded`, and `hybrid`.**
  - *Behavior:* `rule-based` when the LLM is disabled (`1827-1829`); `degraded` when the client raises `LLMAnalysisError` or any exception (`1835-1842`); `hybrid` only after a successful structured response (`1847`). On degrade, `provider` and `model` remain the rule-based values.

- **Explanation merging is append-only.**
  - *Behavior:* `_merge_explanation` (`1734-1760`) appends an `"LLM insight: ..."` point, the LLM key points, and a beginner tip to `key_points`. It never replaces `summary`, `complexity`, counts, or risk. Deduplication is exact-string comparison only.

- **Suggestion merging discards LLM metadata.**
  - *Behavior:* `_merge_suggestions` (`1763-1814`) appends every LLM item as `category="AI Suggestion"` and `priority="medium"`, ignoring LLM line numbers and severity. If both `title` and `reason` are missing, the description is the literal `"AI Suggestion"`. `next_steps` uses only the first non-empty string; because the rule engine always sets `next_step`, the LLM step becomes a low-priority suggestion instead.

- **The LLM response shape is trusted after the call.**
  - *Behavior:* the `try` at `1831-1842` wraps only the client call; `llm_result.get(...)` at `1849` and later is outside it. A client that returns `None` or a non-dict raises `AttributeError` and is **not** converted to `"degraded"`.

- **`optimized_version` is hybrid-only.**
  - *Behavior:* rule-based responses always carry `None` (`1730`); hybrid sets it only when the LLM returns a non-empty string (`1854-1857`).

---

## Cross-Module Contracts

- **Line numbers and snippets** come from `line_utils.format_code_snippet`, which uses `splitlines()` and neutralizes raw `<script>` tags (`line_utils.py:20-24`). Any rule that computes its line with `count("\n")` can disagree on exotic separators; see [Line Utils edge cases](LINE_UTILS_EDGE_CASES.md).
- **The Python AST analyzer** returns a `Syntax Error` issue instead of raising (`ast_analyzer.py:190-211`), which is why `analyze_python_ast` can be called unguarded at `986` while the second `ast_analyze` pass must catch `SyntaxError` at `1063`.
- **The LLM client** guarantees a dict on success and raises `LLMAnalysisError` on failure (`llm_analysis.py`), but `hybrid_analysis` only validates the exception path, not the returned shape; see [LLM Analysis edge cases](LLM_ANALYSIS_EDGE_CASES.md).

---

## Change Checklist

Update this document when you:

- add, remove, or re-label a `BugPattern`, or change its `languages`, `detector`, or multiline tokens;
- change `LANG_SIGNATURES`, the hint map, or the scoring/tie-break logic;
- change a suggestion threshold, add a suggestion shape, or add/remove a response key;
- change the `run_explanation` or `debug_code` regexes;
- change a mode string or the merge behavior in `_merge_explanation` / `_merge_suggestions`.

Keep these suites green: `backend/tests/test_code_assistant.py`, `backend/tests/test_python_ast_analyzer.py`, `backend/tests/test_line_references.py`, and `backend/tests/test_suggestions_performance.py`.
