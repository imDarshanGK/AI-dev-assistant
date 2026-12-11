"""
QyverixAI — Rule-Based Code Analysis Engine
Covers 40+ patterns across Python, JavaScript, TypeScript, Java, C++, PHP and Rust.
"""

from __future__ import annotations

import ast
import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

from .ast_analyzer import analyze as ast_analyze
from .line_utils import format_code_snippet
from .llm_analysis import LLMAnalysisError, llm_analysis_client

logger = logging.getLogger("ai_assistant.api")

# ── Language Detection ─────────────────────────────────────────────────────────
LANG_SIGNATURES: dict[str, list[str]] = {
    "Python": [
        r"\bdef\s+\w+\s*\(",
        r"\bimport\s+\w+",
        r"\bprint\s*\(",
        r":\s*$",
        r"\belif\b",
        r"\bself\b",
        r"#.*",
        r"\bNone\b",
    ],
    "JavaScript": [
        r"\bconst\b|\blet\b|\bvar\b",
        r"function\s+\w+\s*\(",
        r"=>\s*[{(]",
        r"console\.log\(",
        r"require\(",
        r"export\s+(default|const)",
    ],
    "TypeScript": [
        r":\s*(string|number|boolean|any|void|never)\b",
        r"\binterface\s+\w+",
        r"\btype\s+\w+\s*=",
        r"<\w+>",
        r"as\s+\w+",
        r"readonly\s+\w+",
    ],
    "Java": [
        r"\bpublic\s+(class|void|static)\b",
        r"\bSystem\.out\.print",
        r"\bimport\s+java\.",
        r"@Override",
        r"\bnew\s+\w+\s*\(",
    ],
    "C++": [
        r"#include\s*<",
        r"\bstd::\w+",
        r"\bcout\s*<<",
        r"\bint\s+main\s*\(",
        r"::\w+",
    ],
    "Swift": [
        r"\bfunc\s+\w+\s*\(",
        r"\bvar\s+\w+\s*:",
        r"\blet\s+\w+\s*=",
        r"print\s*\(",
        r"import\s+\w+",
        r"guard\s+let\b",
    ],
    "PHP": [
        r"<\?php",
        r"\$\w+\s*=",
        r"\becho\s+",
        r"\bfunction\s+\w+\s*\(",
        r"\barray\s*\(",
        r"->\w+",
    ],
    "Rust": [
        r"\bfn\s+\w+\s*\(",
        r"\blet\s+mut\b",
        r"\buse\s+std::",
        r"println!\(",
        r"\bimpl\b",
        r"\bOption<\w+>",
    ],
    "Kotlin": [
        r"\bfun\s+\w+\s*\(",
        r"\bval\s+\w+",
        r"\bvar\s+\w+",
        r"println\s*\(",
        r"data\s+class\s+\w+",
        r":\s*\w+\s*\?",
    ],
}


def detect_language(code: str, hint: str | None = None) -> str:
    """Detect the programming language of the given code snippet.

    If a language hint is provided, it is treated as a preference—not an
    absolute override. The actual code is analyzed first, and the hint is only
    trusted when it agrees with or is not contradicted by the detected syntax.
    """

    mapping = {
        "python": "Python",
        "py": "Python",
        "javascript": "JavaScript",
        "js": "JavaScript",
        "typescript": "TypeScript",
        "ts": "TypeScript",
        "java": "Java",
        "cpp": "C++",
        "c++": "C++",
        "cxx": "C++",
        "swift": "Swift",
        "php": "PHP",
        "rust": "Rust",
        "rs": "Rust",
        "kotlin": "Kotlin",
        "kt": "Kotlin",
        "kts": "Kotlin",
    }

    scores: dict[str, int] = {lang: 0 for lang in LANG_SIGNATURES}

    for lang, patterns in LANG_SIGNATURES.items():
        for pat in patterns:
            if re.search(pat, code, re.MULTILINE):
                scores[lang] += 1

    best_language = max(scores, key=scores.get)
    best_score = scores[best_language]

    # If no language signatures matched, fall back to the hint (if valid)
    if best_score == 0:
        if hint:
            normalized = hint.strip().lower()
            if normalized in mapping:
                return mapping[normalized]
        return "Unknown"

    # If a hint exists, trust it only when it isn't clearly contradicted
    if hint:
        normalized = hint.strip().lower()
        hinted = mapping.get(normalized)

        if hinted:
            hint_score = scores.get(hinted, 0)

            # If the hinted language is almost as likely, keep it.
            if hint_score >= best_score - 1:
                return hinted

    # Otherwise return the detected language
    return best_language


# ── Cyclomatic Complexity ──────────────────────────────────────────────────────
_DECISION_RE = re.compile(
    r"\b(if|elif|else|for|while|and|or|case|catch|except)\b|\?(?![?:.])",
    re.MULTILINE,
)

_RISK_THRESHOLDS: tuple[tuple[int, str], ...] = (
    (5, "Simple"),
    (10, "Moderate"),
    (20, "High"),
)


def calculate_cyclomatic_complexity(code: str, language: str) -> tuple[int, str]:
    """Calculate the cyclomatic complexity of a code snippet.

    Uses a simplified McCabe formula: M = decision points + 1, where decision
    points are control-flow keywords (if, elif, else, for, while, and, or,
    case, catch, except) and ternary operators.

    Args:
        code: The source code to analyse.
        language: The programming language of the code.

    Returns:
        A tuple of (score, risk) where risk is one of "Simple", "Moderate",
        "High", or "Very High".
    """
    score = len(_DECISION_RE.findall(code)) + 1
    for threshold, label in _RISK_THRESHOLDS:
        if score <= threshold:
            return score, label
    return score, "Very High"


# ── Complexity Estimation ──────────────────────────────────────────────────────
def estimate_complexity(code: str) -> str:
    """Estimate the overall complexity level of the given code snippet.

    Args:
        code: The source code to evaluate.

    Returns:
        Complexity level as a string from Beginner to Expert.
    """

    lines = [
        line
        for line in code.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    n = len(lines)
    branches = len(
        re.findall(r"\b(if|elif|else|for|while|switch|case|try|catch|except)\b", code)
    )
    funcs = len(re.findall(r"\bdef\b|\bfunction\b|\bfunc\b|\bfn\b", code))

    if n <= 20 and branches <= 3 and funcs <= 2:
        return "Beginner"
    if n <= 80 and branches <= 10:
        return "Intermediate"
    if n <= 200:
        return "Advanced"
    return "Expert"


def chat_fallback_reply(
    message: str,
    code: str | None,
    history: list[str],
    level: str,
) -> str:
    """Return a simple fallback chat response when the LLM is unavailable."""
    message_text = (message or "").strip()
    code_text = code or ""
    recent_history = " ".join(history[-3:]) if history else ""

    if not code_text:
        base = (
            "I can’t access the AI service right now, but I’m still here to help. "
            "Please retry when the assistant is available."
        )
        if message_text:
            base += f" Your question was: {message_text}"
        return base

    language = detect_language(code_text)
    complexity = estimate_complexity(code_text)
    response_parts = [
        f"I detected {language} code with an estimated {complexity.lower()} complexity.",
        f"At {level} level, focus on the main intent of the code and any notable branching or error-prone logic.",
    ]

    if message_text:
        response_parts.append(f"You asked: {message_text}.")

    if "error" in message_text.lower() or "bug" in message_text.lower():
        response_parts.append(
            "Check for common issues such as missing imports, incorrect indentation, or unexpected variable values."
        )
    else:
        response_parts.append(
            "Try describing the core behavior in plain language and mention the most important statement or loop."
        )

    if recent_history:
        response_parts.append(f"Recent chat context: {recent_history}.")

    return " ".join(response_parts)


# ── Bug Patterns ───────────────────────────────────────────────────────────────
@dataclass
class BugPattern:
    name: str
    pattern: str
    description: str
    suggestion: str
    severity: str
    languages: list[str] = field(
        default_factory=lambda: [
            "Python",
            "JavaScript",
            "TypeScript",
            "Java",
            "C++",
            "PHP",
            "Rust",
        ]
    )
    detector: str | None = None


BUG_PATTERNS: list[BugPattern] = [
    # ── Python ──

    BugPattern("ZeroDivisionError", r"\w+\s*/\s*\w+",
               "Potential division by zero — divisor may be 0 at runtime.",
               "Guard the divisor: `if divisor == 0: return None` or raise ValueError.",
               "error", ["Python"]),

    BugPattern("Bare Except", r"except\s*:",
               "`except:` catches ALL exceptions including SystemExit and KeyboardInterrupt.",
               "Use `except Exception as e:` to avoid swallowing system signals.",
               "warning", ["Python"]),

    BugPattern("Eval Usage", r"\beval\s*\(",
               "`eval()` executes arbitrary code — severe security risk.",
               "Replace with `ast.literal_eval()` for safe expression evaluation.",
               "error", ["Python", "JavaScript"]),

    BugPattern("Exec Usage", r"\bexec\s*\(",
               "`exec()` runs arbitrary code strings — critical security vulnerability.",
               "Refactor logic to avoid dynamic code execution entirely.",
               "error", ["Python"]),

    BugPattern("Mutable Default Arg", r"def\s+\w+\s*\([^)]*=\s*(\[\]|\{\}|\(\))",
               "Mutable default argument shared across all calls — classic Python gotcha.",
               "Use `None` as default and assign inside the function body.",
               "warning", ["Python"]),

    BugPattern("Hardcoded Secret", r"(password|secret|api_key|token|passwd)\s*=\s*['\"][^'\"]{4,}['\"]",
               "Hardcoded credential found in source code.",
               "Use `os.getenv('KEY')` or a secrets manager. Never commit secrets.",
               "error"),

    BugPattern("Print Debugging", r"\bprint\s*\(.*debug|TODO|FIXME|HACK",
               "Debug print statement left in production code.",
               "Use the `logging` module with appropriate log levels instead.",
               "info", ["Python"]),

    BugPattern("Wildcard Import", r"from\s+\w+\s+import\s+\*",
               "`import *` pollutes the namespace and hides dependencies.",
               "Explicitly import only what you need.",
               "warning", ["Python"]),

    BugPattern("Global Variable", r"^\s*global\s+\w+",
               "Global variables make code harder to test and reason about.",
               "Pass the value as a parameter or use a class to encapsulate state.",
               "info", ["Python"]),

    BugPattern("Unused Variable", r"^\s*(_[a-z]\w*)\s*=\s*.+",
               "Variable assigned but potentially never used (prefixed convention).",
               "Remove the assignment or prefix with `_` to signal it's intentional.",
               "info", ["Python"]),

    BugPattern("No Type Hints", r"def\s+\w+\s*\([^)]*\)\s*:",
               "Function has no type annotations — reduces IDE support and readability.",
               "Add type hints: `def func(x: int, y: str) -> bool:`",
               "info", ["Python"]),

    BugPattern("String Concatenation in Loop", r"(for|while).+\n.+\+=\s*['\"]",
               "String concatenation inside a loop is O(n²) — very slow for large inputs.",
               "Collect strings in a list and use `''.join(parts)` at the end.",
               "warning", ["Python"]),

    BugPattern("Missing __init__", r"class\s+\w+[^:]*:\n(?!\s+def __init__)",
               "Class defined without `__init__` — may cause AttributeError on attribute access.",
               "Add `def __init__(self):` to initialize instance state.",
               "info", ["Python"]),

    BugPattern("Comparison to None", r"==\s*None|!=\s*None",
               "Using `==` / `!=` to compare with None is not idiomatic.",
               "Use `is None` or `is not None` for identity comparison.",
               "info", ["Python"]),

    BugPattern("Assert in Production", r"^\s*assert\s+",
               "`assert` statements are stripped when Python runs with `-O` flag.",
               "Use explicit `if not condition: raise ValueError(...)` instead.",
               "warning", ["Python"]),

    BugPattern(
        "Shadowing Built-ins",
        r"def\s+(list|dict|id)\s*\(",
        "Shadowing Python built-in names can cause unexpected behaviour.",
        "Rename the function to avoid shadowing built-in functions.",
        "warning",
        ["Python"]
    ),

    BugPattern(
        "F-string Without Variable",
        r'f"(?!.*\{).*"|f\'(?!.*\{).*\'' ,
        "Using an f-string without variable interpolation is unnecessary.",
        "Remove the f-prefix if no interpolation is needed.",
        "info",
        ["Python"]
    ),

    BugPattern(
        "Empty Except With Pass",
        r"except\s*:\s*pass",
        "Silently swallowing exceptions hides bugs and makes debugging difficult.",
        "Log the exception at minimum instead of using an empty except block.",
        "error",
        ["Python"]
    ),

    BugPattern(
        "Open File Without Context Manager",
        r"(?<!with\s)open\s*\(",
        "Opening files without a context manager may leave files unclosed.",
        "Use `with open(...) as f:` to ensure the file is always closed.",
        "warning",
        ["Python"]
    ),

    BugPattern(
        "Bare Return In Non-Void Function",
        r"return\s*$",
        "Using a bare return may lead to inconsistent return types in functions.",
        "Return a consistent type or explicitly use `return None`.",
        "info",
        ["Python"]
    ),

    BugPattern(
        "Typeof Equality Issue",
        r'typeof\s+\w+\s*==\s*["\']',
        "Using == in typeof checks may cause coercion issues.",
        "Use === instead of == for type comparisons.",
        "warning",
        ["JavaScript", "TypeScript"]
    ),

    BugPattern(
        "setTimeout String Usage",
        r'setTimeout\s*\(\s*["\']|setInterval\s*\(\s*["\']',
        "Passing strings to setTimeout/setInterval behaves like eval().",
        "Pass a function reference instead of a string.",
        "warning",
        ["JavaScript", "TypeScript"]
    ),

    BugPattern(
        "Async Await Without Try Catch",
        r"await\s+\w+\(",
        "Await used without visible error handling.",
        "Wrap async code inside try/catch blocks.",
        "info",
        ["JavaScript", "TypeScript"]
    ),

    BugPattern(
        "Unsafe Window Location Assignment",
        r"window\.location\s*=",
        "Direct window.location assignment may allow open redirects.",
        "Validate URLs before redirecting users.",
        "warning",
        ["JavaScript", "TypeScript"]
    ),

    BugPattern(
        "Prototype Pollution Risk",
        r'__proto__|\["__proto__"\]',
        "Prototype pollution vulnerability risk detected.",
        "Avoid modifying __proto__; use Object.create(null).",
        "error",
        ["JavaScript", "TypeScript"]
    ),

    # ── JavaScript / TypeScript ──
    BugPattern(
        "ZeroDivisionError",
        r"\w+\s*/\s*\w+",
        "Potential division by zero — divisor may be 0 at runtime.",
        "Guard the divisor: `if divisor == 0: return None` or raise ValueError.",
        "error",
        ["Python"],
    ),
    BugPattern(
        "Bare Except",
        r"except\s*:",
        "`except:` catches ALL exceptions including SystemExit and KeyboardInterrupt.",
        "Use `except Exception as e:` to avoid swallowing system signals.",
        "warning",
        ["Python"],
    ),
    BugPattern(
        "Eval Usage",
        r"\beval\s*\(",
        "`eval()` executes arbitrary code — severe security risk.",
        "Replace with `ast.literal_eval()` for safe expression evaluation.",
        "error",
        ["Python", "JavaScript"],
    ),
    BugPattern(
        "Exec Usage",
        r"\bexec\s*\(",
        "`exec()` runs arbitrary code strings — critical security vulnerability.",
        "Refactor logic to avoid dynamic code execution entirely.",
        "error",
        ["Python"],
    ),
    BugPattern(
        "Mutable Default Arg",
        r"def\s+\w+\s*\([^)]*=\s*(\[\]|\{\}|\(\))",
        "Mutable default argument shared across all calls — classic Python gotcha.",
        "Use `None` as default and assign inside the function body.",
        "warning",
        ["Python"],
    ),
    BugPattern(
        "Hardcoded Secret",
        r"(password|secret|api_key|token|passwd)\s*=\s*['\"][^'\"]{4,}['\"]",
        "Hardcoded credential found in source code.",
        "Use `os.getenv('KEY')` or a secrets manager. Never commit secrets.",
        "error",
    ),
    BugPattern(
        "Print Debugging",
        r"\bprint\s*\(.*debug|TODO|FIXME|HACK",
        "Debug print statement left in production code.",
        "Use the `logging` module with appropriate log levels instead.",
        "info",
        ["Python"],
    ),
    BugPattern(
        "Wildcard Import",
        r"from\s+\w+\s+import\s+\*",
        "`import *` pollutes the namespace and hides dependencies.",
        "Explicitly import only what you need.",
        "warning",
        ["Python"],
    ),
    BugPattern(
        "Global Variable",
        r"^\s*global\s+\w+",
        "Global variables make code harder to test and reason about.",
        "Pass the value as a parameter or use a class to encapsulate state.",
        "info",
        ["Python"],
    ),
    BugPattern(
        "Unused Variable",
        r"^\s*(_[a-z]\w*)\s*=\s*.+",
        "Variable assigned but potentially never used (prefixed convention).",
        "Remove the assignment or prefix with `_` to signal it's intentional.",
        "info",
        ["Python"],
    ),
    BugPattern(
        "No Type Hints",
        r"def\s+\w+\s*\([^)]*\)\s*:",
        "Function has no type annotations — reduces IDE support and readability.",
        "Add type hints: `def func(x: int, y: str) -> bool:`",
        "info",
        ["Python"],
    ),
    BugPattern(
        "String Concatenation in Loop",
        r"(for|while).+\n.+\+=\s*['\"]",
        "String concatenation inside a loop is O(n²) — very slow for large inputs.",
        "Collect strings in a list and use `''.join(parts)` at the end.",
        "warning",
        ["Python"],
    ),
    BugPattern(
        "Missing __init__",
        r"class\s+\w+[^:\n]*:\n(?!\s+def __init__)",
        "Class defined without `__init__` — may cause AttributeError on attribute access.",
        "Add `def __init__(self):` to initialize instance state.",
        "info",
        ["Python"],
    ),
    BugPattern(
        "Comparison to None",
        r"==\s*None|!=\s*None",
        "Using `==` / `!=` to compare with None is not idiomatic.",
        "Use `is None` or `is not None` for identity comparison.",
        "info",
        ["Python"],
    ),
    BugPattern(
        "Assert in Production",
        r"^\s*assert\s+",
        "`assert` statements are stripped when Python runs with `-O` flag.",
        "Use explicit `if not condition: raise ValueError(...)` instead.",
        "warning",
        ["Python"],
    ),
    BugPattern(
        "Typeof Equality Issue",
        r'typeof\s+\w+\s*==\s*["\']',
        "Using == in typeof checks may cause coercion issues.",
        "Use === instead of == for type comparisons.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "setTimeout String Usage",
        r'setTimeout\s*\(\s*["\']|setInterval\s*\(\s*["\']',
        "Passing strings to setTimeout/setInterval behaves like eval().",
        "Pass a function reference instead of a string.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Async Await Without Try Catch",
        r"await\s+\w+\(",
        "Await used without visible error handling.",
        "Wrap async code inside try/catch blocks.",
        "info",
        ["JavaScript", "TypeScript"],
        detector="await_without_try_catch",
    ),
    BugPattern(
        "Unsafe Window Location Assignment",
        r"window\.location\s*=(?!=)",
        "Direct window.location assignment may allow open redirects.",
        "Validate URLs before redirecting users.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Prototype Pollution Risk",
        r"""\.__proto__\s*=(?!=)|__proto__\s*["']?\s*\]\s*=(?!=)""",
        "Prototype pollution vulnerability risk detected.",
        "Avoid modifying __proto__; use Object.create(null).",
        "error",
        ["JavaScript", "TypeScript"],
    )
    # ── JavaScript / TypeScript ──
    BugPattern(
        "Var Usage",
        r"\bvar\s+\w+",
        "`var` has function scope and hoisting — source of subtle bugs.",
        "Replace with `const` (default) or `let` (mutable) for block scoping.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "== Instead of ===",
        r"[^=!]==[^=]|[^=!]!=[^=]",
        "Loose equality `==` performs type coercion and causes unexpected results.",
        "Always use strict equality `===` and `!==`.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Console.log Left In",
        r"console\.(log|warn|error|debug)\s*\(",
        "Console statement left in production code.",
        "Remove or replace with a proper logging library.",
        "info",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Callback Hell",
        r"function\s*\([^)]*\)\s*\{[\s\S]{0,200}function\s*\([^)]*\)\s*\{[\s\S]{0,200}function",
        "Deeply nested callbacks — hard to read and debug.",
        "Refactor using `async/await` or Promise chaining.",
        "warning",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Any Type",
        r":\s*any\b",
        "TypeScript `any` disables type checking — defeats the purpose of TypeScript.",
        "Use a specific type, `unknown`, or a union type instead.",
        "warning",
        ["TypeScript"],
    ),
    BugPattern(
        "Non-null Assertion",
        r"\w+![\.\[]",
        "Non-null assertion `!` overrides TypeScript safety — can cause runtime errors.",
        "Add a proper null check: `if (value) { ... }`",
        "warning",
        ["TypeScript"],
    ),
    BugPattern(
        "Promise Not Awaited",
        r"(?<!await\s)\bfetch\s*\(|\bnew\s+Promise\s*\(",
        "Promise may not be awaited — errors silently swallowed.",
        "Add `await` or attach `.catch()` to handle rejections.",
        "error",
        ["JavaScript", "TypeScript"],
    ),
    BugPattern(
        "InnerHTML XSS",
        r"\.innerHTML\s*=",
        "Setting `innerHTML` directly can introduce XSS vulnerabilities.",
        "Use `textContent` for plain text, or sanitize HTML with DOMPurify.",
        "error",
        ["JavaScript", "TypeScript"],
    ),
    # ── Java ──
    BugPattern(
        "Null Pointer Risk",
        r"\w+\s*\.\s*\w+\s*\(",
        "Method called on object that may be null — NullPointerException risk.",
        "Add null check: `if (obj != null) { ... }` or use `Optional<T>`.",
        "warning",
        ["Java"],
    ),
    BugPattern(
        "Raw Type",
        r"\b(List|Map|Set|Collection)\s+\w+\s*=",
        "Raw generic type used — bypasses compile-time type safety.",
        "Parameterize: `List<String>`, `Map<String, Integer>`, etc.",
        "warning",
        ["Java"],
    ),
    BugPattern(
        "Catching Exception",
        r"catch\s*\(\s*Exception\s+\w+\s*\)",
        "Catching base `Exception` is too broad — hides bugs.",
        "Catch specific exceptions: `IOException`, `IllegalArgumentException`, etc.",
        "warning",
        ["Java"],
    ),
    BugPattern(
        "String == Comparison",
        r"\"[^\"]+\"\s*==\s*\w+|\w+\s*==\s*\"[^\"]+\"",
        "String compared with `==` checks reference, not value.",
        'Use `.equals()`: `str.equals("value")` or `Objects.equals(a, b)`.',
        "error",
        ["Java"],
    ),
    BugPattern(
        "System.exit in Library",
        r"System\.exit\s*\(",
        "`System.exit()` terminates the entire JVM — catastrophic in library code.",
        "Throw an exception instead and let the caller decide.",
        "error",
        ["Java"],
    ),
    # ── C++ ──
    BugPattern(
        "Memory Leak",
        r"\bnew\b(?!.*\bdelete\b)",
        "`new` allocation without matching `delete` — memory leak.",
        "Use `std::unique_ptr<T>` or `std::shared_ptr<T>` for automatic memory management.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Unsafe gets/scanf",
        r"\bgets\s*\(|\bscanf\s*\(",
        "`gets()` and unsafe `scanf()` can overflow the buffer.",
        "Use `fgets()` or `std::cin` with input validation.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Using namespace std",
        r"using\s+namespace\s+std\s*;",
        "`using namespace std` in headers pollutes the global namespace.",
        "Prefix with `std::` or limit scope to function bodies.",
        "warning",
        ["C++"],
    ),
    BugPattern(
        "Signed/Unsigned Mismatch",
        r"\bint\b.*\bsize\(\)|\.size\(\)\s*[<>]=?\s*\bint\b",
        "Comparing signed `int` with unsigned `.size()` — undefined behavior on overflow.",
        "Cast to `(int)` or use `std::ssize()` (C++20).",
        "warning",
        ["C++"],
    ),
    BugPattern(
        "Void Main",
        r"\bvoid\s+main\s*\(",
        "`void main()` is non-standard C++ and results in a compilation error.",
        "Use `int main()` and return 0 at the end.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Single Quotes for String",
        r"'[^'\\]{2,}'",
        "Single quotes are used for strings. In C++, single quotes are strictly for single characters.",
        'Use double quotes `"..."` for string literals.',
        "error",
        ["C++"],
    ),
    BugPattern(
        "Missing Semicolon",
        r"^(?!.*\b(if|for|while|switch|catch)\b)(?!.*[{}#])(?!^\s*(int|float|double|char|long|short|bool|string|void)\s+\w+\s*\([^)]*\)\s*$).*\b(cout|cin|return|int|float|double|char|long|short|bool|string)\b[^;]*[^\s;]\s*$",  # noqa: E501
        "Missing semicolon at the end of the statement.",
        "Add a semicolon `;` at the end of the line.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Incomplete Assignment",
        r"=\s*$",
        "Statement ends abruptly with an assignment operator.",
        "Provide a value for the assignment.",
        "error",
        ["C++", "Java", "Python", "JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Semicolon After Loop",
        r"\b(for|while)\s*\([^)]*\)\s*;",
        "Semicolon immediately after loop condition creates an empty loop body.",
        "Remove the semicolon so the loop executes the intended block.",
        "error",
        ["C++", "Java", "JavaScript", "TypeScript"],
        detector="semicolon_after_loop",
    ),
    BugPattern(
        "Type Mismatch: String to Int",
        r"\b(int|long|short)\s+[a-zA-Z_]\w*\s*=\s*\"[^\"]*\"",
        "Attempting to assign a string literal to an integer variable.",
        "Use `std::string` for strings, or parse the string using `std::stoi`.",
        "error",
        ["C++", "Java"],
    ),
    BugPattern(
        "Uninitialized Variable Risk",
        r"^\s*(int|float|double|char|long|short)\s+[a-zA-Z_]\w*\s*;\s*$",
        "Variable is declared without an initial value. Using it before assignment causes undefined behavior.",
        "Initialize the variable upon declaration (e.g., `= 0;`).",
        "warning",
        ["C++"],
    ),
    BugPattern(
        "Float Equality",
        r"==\s*\d+\.\d+",
        "Directly comparing floating point numbers with `==` is unsafe due to precision issues.",
        "Compare the absolute difference with an epsilon value (e.g., `abs(a - b) < 1e-9`).",
        "warning",
        ["C++", "Java", "Python", "JavaScript"],
    ),
    BugPattern(
        "Variable Length Array",
        r"\b(int|float|double|char|long|short)\s+[a-zA-Z_]\w*\s*\[\s*[a-zA-Z_]\w*\s*\]\s*;",
        "Using a variable to define an array size (VLA) is not standard C++ and fails on some compilers.",
        "Use `std::vector` for dynamically sized arrays.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Negative Array Index",
        r"\[\s*-\s*\d+\s*\]",
        "Hardcoded negative index detected. In C++ this accesses memory out of bounds.",
        "Ensure array indices are 0 or greater.",
        "error",
        ["C++", "Java", "JavaScript", "TypeScript"],
    ),
    BugPattern(
        "C-Style Array",
        r"\b(int|float|double|char|long|short)\s+[a-zA-Z_]\w*\s*\[\s*\d+\s*\]\s*;",
        "Raw C-style arrays do not carry their size and unsafely decay to pointers.",
        "Use `std::array<T, N>` for fixed-size arrays.",
        "info",
        ["C++"],
    ),
    BugPattern(
        "Vector Pass by Value",
        r"\b\w+\s*\(\s*std::vector\s*<\s*[\w:]+\s*>\s+\w+\s*[,)]",
        "Passing a `std::vector` by value creates a full, expensive copy.",
        "Pass by const reference (e.g., `const std::vector<T>&`) unless you need to mutate a copy.",
        "warning",
        ["C++"],
    ),
    BugPattern(
        "Vector Unsigned Underflow",
        r"\.size\(\)\s*-\s*1",
        "Vector `.size()` is unsigned. If empty, subtracting 1 causes an underflow to a huge number.",
        "Always check `.empty()` first, or cast size to a signed integer.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "malloc in C++",
        r"\bmalloc\s*\(",
        "C-style `malloc` allocates memory but does not call C++ constructors.",
        "Use `new` or `std::make_unique` instead.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Dangling Pointer Return",
        r"return\s+&\s*\w+\s*;",
        "Returning the address of a local variable creates a dangling pointer.",
        "Return by value, or allocate on the heap and return a smart pointer.",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Missing Hash in Include",
        r"^\s*include\s*[<\"]",
        "Preprocessor directives must start with a `#`.",
        "Add a `#` at the beginning of the line (e.g., `#include`).",
        "error",
        ["C++"],
    ),
    BugPattern(
        "Semicolon in Condition",
        r"\b(if|while|switch)\s*\([^)]*;\s*\)",
        "Condition blocks (if, while, switch) should not contain semicolons.",
        "Remove the semicolon from inside the parentheses.",
        "error",
        ["C++", "Java", "JavaScript", "TypeScript"],
    ),
    BugPattern(
        "Malformed For-Loop",
        r"\bfor\s*\([^;:]*(?:;[^;:]*)?\)",
        "A traditional for-loop must contain exactly two semicolons.",
        "Ensure you have two semicolons separating the initialization, condition, and increment statements.",
        "error",
        ["C++", "Java", "JavaScript", "TypeScript"],
        detector="malformed_for_loop",
    ),
    # ── PHP ──
    BugPattern(
        "PHP MySQL Deprecated",
        r"\bmysql_\w+\s*\(",
        "`mysql_*` functions are removed in PHP 7+ — critical compatibility issue.",
        "Use `mysqli_*` or PDO with prepared statements instead.",
        "error",
        ["PHP"],
    ),
    BugPattern(
        "PHP SQL Injection",
        r"\$_(GET|POST|REQUEST|COOKIE)\[.+\].*\b(mysql_query|mysqli_query|pg_query)\b",
        "User input passed directly to a database query — SQL injection risk.",
        "Use prepared statements with parameterised queries via PDO or mysqli.",
        "error",
        ["PHP"],
    ),
    BugPattern(
        "PHP XSS",
        r"echo\s+.*\$_(GET|POST|REQUEST|COOKIE)",
        "Unescaped user input echoed directly — Cross-Site Scripting (XSS) vulnerability.",
        "Wrap output with `htmlspecialchars($var, ENT_QUOTES, 'UTF-8')`.",
        "error",
        ["PHP"],
    ),
    BugPattern(
        "PHP Extract",
        r"\bextract\s*\(\s*\$_(GET|POST|REQUEST|COOKIE)",
        "`extract()` on user input can overwrite arbitrary variables — severe security risk.",
        "Never call `extract()` on untrusted data. Access keys explicitly instead.",
        "error",
        ["PHP"],
    ),
    BugPattern(
        "PHP Variable Variables",
        r"\$\$\w+",
        "Variable variables (`$$var`) make code unpredictable and hard to debug.",
        "Use an associative array instead of variable variables.",
        "warning",
        ["PHP"],
    ),
    BugPattern(
        "PHP Error Suppression",
        r"@\w+\s*\(",
        "The `@` error suppression operator hides errors silently.",
        "Handle errors explicitly with try/catch or check return values.",
        "warning",
        ["PHP"],
    ),
    # ── Rust ──
    BugPattern(
        "Unwrap Usage",
        r"\.unwrap\s*\(\s*\)",
        "`.unwrap()` panics if the value is `None` or `Err` — unsafe in production.",
        "Use `match`, `if let`, `unwrap_or`, or the `?` operator for safe error handling.",
        "warning",
        ["Rust"],
    ),
    BugPattern(
        "Unsafe Block",
        r"\bunsafe\s*\{",
        "`unsafe` block bypasses Rust's memory safety guarantees.",
        "Isolate unsafe code, document why it is safe, and minimise its scope.",
        "warning",
        ["Rust"],
    ),
    BugPattern(
        "Panic Usage",
        r"\bpanic!\s*\(",
        "`panic!()` crashes the thread — avoid in library code.",
        "Return a `Result<T, E>` instead so callers can handle the error.",
        "warning",
        ["Rust"],
    ),
    BugPattern(
        "Expect Usage",
        r"\.expect\s*\(\s*['\"]",
        "`.expect()` panics with a message but still crashes on `None`/`Err`.",
        "Use `?` or explicit `match`/`unwrap_or_else` for recoverable error handling.",
        "info",
        ["Rust"],
    ),
    BugPattern(
        "Clone Overuse",
        r"\.clone\s*\(\s*\)",
        "Excessive `.clone()` calls can hurt performance by copying heap data.",
        "Consider borrowing (`&T`) or using `Rc`/`Arc` for shared ownership instead.",
        "info",
        ["Rust"],
    ),
]


def _is_multiline_pattern(pattern: str) -> bool:
    """Return True if a regex pattern is intended to match across multiple lines.

    Such patterns contain constructs (a literal ``\\n``, or a character class
    such as ``[\\s\\S]`` / ``[\\d\\D]`` / ``[\\w\\W]``) that can only match when
    the regex is run against the full, un-split source code. The per-line scan
    in :func:`run_bug_detection` strips newlines, so these patterns would
    otherwise never fire and remain dead code.
    """
    return any(token in pattern for token in (r"\n", r"[\s\S]", r"[\d\D]", r"[\w\W]"))


def _iter_js_tokens(code: str, punctuation: str = "") -> Iterator[tuple[str, str, int]]:
    """Yield ``(kind, value, position)`` tokens for JavaScript/TypeScript source.

    Only identifiers and braces are emitted by default; everything else is
    punctuation most detectors do not need. A detector that does need some of it
    passes those characters in ``punctuation`` and receives them as ``punct``
    tokens. Comments, quoted strings and template literals are skipped entirely
    so brace matching and keyword lookup never see code-like text inside them.

    The comment and string syntax is shared with Java and C++, so the loop
    detectors use this tokenizer for those languages as well.
    """
    i = 0
    length = len(code)
    while i < length:
        ch = code[i]

        if ch.isspace():
            i += 1
            continue

        if ch == "/" and code.startswith("//", i):
            newline = code.find("\n", i + 2)
            i = length if newline == -1 else newline + 1
            continue

        if ch == "/" and code.startswith("/*", i):
            end = code.find("*/", i + 2)
            i = length if end == -1 else end + 2
            continue

        if ch in ("'", '"', "`"):
            i += 1
            while i < length:
                if code[i] == "\\":
                    i += 2
                    continue
                if code[i] == ch:
                    i += 1
                    break
                i += 1
            continue

        if ch.isalpha() or ch in "_$":
            start = i
            i += 1
            while i < length and (code[i].isalnum() or code[i] in "_$"):
                i += 1
            yield ("ident", code[start:i], start)
            continue

        if ch.isdigit():
            # Consume the literal whole so a C++ digit separator (`1'000`) is
            # not mistaken for the start of a character literal.
            i += 1
            while i < length and (
                code[i].isalnum()
                or code[i] == "_"
                or (code[i] == "'" and code[i + 1 : i + 2].isalnum())
            ):
                i += 1
            continue

        if ch in "{}":
            yield ("brace", ch, i)
            i += 1
            continue

        if ch in punctuation:
            yield ("punct", ch, i)

        i += 1


def _matching_brace(tokens: list[tuple[str, str, int]], open_index: int) -> int | None:
    """Return the index of the ``}`` matching the ``{`` at ``open_index``."""
    depth = 0
    for index in range(open_index, len(tokens)):
        kind, value, _ = tokens[index]
        if kind != "brace":
            continue
        if value == "{":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return index
    return None


def _await_lines_outside_try(code: str) -> list[int]:
    """Return line numbers of ``await`` uses not covered by a ``try``/``catch``.

    A ``try`` body only counts as handled when it is immediately followed by a
    ``catch`` clause; a lone ``finally`` still lets the rejection escape. ``await``
    occurrences inside a ``catch`` block are outside every try-body span and are
    reported, matching the conservative intent of the rule.
    """
    tokens = list(_iter_js_tokens(code))
    handled_spans: list[tuple[int, int]] = []

    for index, (kind, value, _) in enumerate(tokens):
        if kind != "ident" or value != "try":
            continue
        if index + 1 >= len(tokens):
            continue
        open_kind, open_value, _ = tokens[index + 1]
        if open_kind != "brace" or open_value != "{":
            continue
        close_index = _matching_brace(tokens, index + 1)
        if close_index is None or close_index + 1 >= len(tokens):
            continue
        next_kind, next_value, _ = tokens[close_index + 1]
        if next_kind == "ident" and next_value == "catch":
            handled_spans.append((tokens[index + 1][2], tokens[close_index][2]))

    flagged: list[int] = []
    for kind, value, position in tokens:
        if kind != "ident" or value != "await":
            continue
        if any(start <= position <= end for start, end in handled_spans):
            continue
        line_no = code.count("\n", 0, position) + 1
        if line_no not in flagged:
            flagged.append(line_no)
    return flagged


@dataclass
class _BracketGroup:
    """What sits directly inside one bracket pair, nested pairs excluded."""

    semicolons: int = 0
    iterates_collection: bool = False
    close_index: int | None = None


@dataclass
class _LoopHeader:
    """A ``for``/``while`` header whose parentheses were matched."""

    keyword: str
    line: int
    semicolons: int
    iterates_collection: bool
    closes_do_while: bool
    followed_by_semicolon: bool


def _token_is(
    tokens: list[tuple[str, str, int]], index: int, kind: str, value: str
) -> bool:
    return index < len(tokens) and tokens[index][:2] == (kind, value)


def _match_brackets(
    code: str, tokens: list[tuple[str, str, int]]
) -> dict[int, _BracketGroup]:
    """Map the token index of each closed opening bracket to its group.

    A single pass keeps this linear however deeply the brackets nest.
    """
    closed: dict[int, _BracketGroup] = {}
    open_groups: list[tuple[int, _BracketGroup]] = []

    for index, (kind, value, position) in enumerate(tokens):
        if kind == "ident":
            # `for (x of xs)` / `for (key in obj)`
            if open_groups and value in ("of", "in"):
                open_groups[-1][1].iterates_collection = True
        elif value in "([{":
            open_groups.append((index, _BracketGroup()))
        elif value in ")]}":
            if open_groups:
                open_index, group = open_groups.pop()
                group.close_index = index
                closed[open_index] = group
        elif not open_groups:
            continue
        elif value == ";":
            open_groups[-1][1].semicolons += 1
        elif value == ":":
            # `for (T item : items)`, but not the `::` scope operator.
            beside_colon = (
                code[position - 1 : position] == ":"
                or code[position + 1 : position + 2] == ":"
            )
            if not beside_colon:
                open_groups[-1][1].iterates_collection = True
    return closed


def _find_loop_headers(code: str) -> list[_LoopHeader]:
    """Return every ``for``/``while`` header in C-style source.

    Parentheses, brackets and braces are matched, so calls, subscripts and
    lambdas inside a header neither end it early nor contribute separators.
    Headers whose closing parenthesis is missing are skipped.
    """
    tokens = list(_iter_js_tokens(code, punctuation="()[];:"))
    groups = _match_brackets(code, tokens)
    headers: list[_LoopHeader] = []
    brace_depth = 0
    # Brace depths at which a `do` is still waiting for its closing `while`.
    open_do_depths: list[int] = []

    for index, (kind, value, position) in enumerate(tokens):
        if kind == "brace":
            brace_depth += 1 if value == "{" else -1
            continue
        if kind != "ident" or value not in ("do", "for", "while"):
            continue
        if position > 0 and code[position - 1] == ".":
            continue
        if value == "do":
            open_do_depths.append(brace_depth)
            continue

        closes_do_while = False
        if value == "while" and open_do_depths and open_do_depths[-1] == brace_depth:
            open_do_depths.pop()
            closes_do_while = True

        open_index = index + 1
        if value == "for" and _token_is(tokens, open_index, "ident", "await"):
            open_index += 1
        if not _token_is(tokens, open_index, "punct", "("):
            continue
        group = groups.get(open_index)
        if group is None or group.close_index is None:
            continue

        headers.append(
            _LoopHeader(
                keyword=value,
                line=code.count("\n", 0, position) + 1,
                semicolons=group.semicolons,
                iterates_collection=group.iterates_collection,
                closes_do_while=closes_do_while,
                followed_by_semicolon=_token_is(
                    tokens, group.close_index + 1, "punct", ";"
                ),
            )
        )
    return headers


def _unique_lines(lines: Iterator[int]) -> list[int]:
    return list(dict.fromkeys(lines))


def _semicolon_after_loop_lines(code: str) -> list[int]:
    """Return lines of loops whose header is directly followed by ``;``.

    The ``while (...)`` that ends a ``do`` loop needs its semicolon and is not
    reported.
    """
    return _unique_lines(
        header.line
        for header in _find_loop_headers(code)
        if header.followed_by_semicolon and not header.closes_do_while
    )


def _malformed_for_loop_lines(code: str) -> list[int]:
    """Return lines of ``for`` loops without exactly two header semicolons.

    Loops that iterate a collection (``of``, ``in`` or ``:``) have no
    semicolons by design and are not reported.
    """
    return _unique_lines(
        header.line
        for header in _find_loop_headers(code)
        if header.keyword == "for"
        and header.semicolons != 2
        and not header.iterates_collection
    )


_BUG_DETECTORS = {
    "await_without_try_catch": _await_lines_outside_try,
    "semicolon_after_loop": _semicolon_after_loop_lines,
    "malformed_for_loop": _malformed_for_loop_lines,
}


def _build_issue(bp: BugPattern, line_no: int, lines: list[str], code: str) -> dict:
    """Shape a detected issue exactly like the regex-based branches."""
    snippet = lines[line_no - 1].strip()[:120] if 0 <= line_no - 1 < len(lines) else ""
    return {
        "type": bp.name,
        "line": line_no,
        "description": bp.description,
        "suggestion": bp.suggestion,
        "severity": bp.severity,
        "code_snippet": snippet,
        "code_context": format_code_snippet(code, [line_no], context_lines=2),
    }


def _run_python_analyzer(analyzer, code: str) -> list[dict]:
    """Run an AST analyzer, returning no findings if it cannot handle the code.

    The AST pass adds to the regex rules. Source the parser rejects or gives up
    on is expected input. Anything else is a bug in the analyzer: it is logged,
    and the request still returns the regex findings instead of a 500.
    """
    try:
        return analyzer(code)
    except (SyntaxError, RecursionError, MemoryError, ValueError):
        return []
    except Exception:
        logger.exception("python_ast_analysis_failed analyzer=%s", analyzer.__name__)
        return []


def run_bug_detection(code: str, language: str) -> list[dict]:
    """Run rule-based bug detection for the provided source code.

    Args:
        code: The source code to analyse.
        language: The detected or selected programming language.

    Returns:
        A list of detected issues with metadata and suggestions.
    """
    from .ast_analyzer import analyze_python_ast

    lines = code.splitlines()
    found: list[dict] = []
    seen: set[str] = set()

    if language == "Python":
        for issue in _run_python_analyzer(analyze_python_ast, code):
            key = f"{issue['type']}:{issue['line']}"
            if key not in seen:
                seen.add(key)
                line_idx = issue["line"] - 1
                issue["code_snippet"] = (
                    lines[line_idx].strip()[:120] if 0 <= line_idx < len(lines) else ""
                )
                issue["code_context"] = format_code_snippet(
                    code, [issue["line"]], context_lines=2
                )
                found.append(issue)

    for bp in BUG_PATTERNS:
        if language not in bp.languages and "All" not in bp.languages:
            continue

        # Some rules need lexical context that a regex cannot express, so they
        # dispatch to a dedicated detector that reports the offending lines.
        if bp.detector:
            detector = _BUG_DETECTORS.get(bp.detector)
            if detector is not None:
                for line_no in detector(code):
                    key = f"{bp.name}:{line_no}"
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(_build_issue(bp, line_no, lines, code))
                continue

        # Multi-line patterns rely on constructs (literal "\n", "[\s\S]", ...)
        # that span more than one line, so they cannot match when the regex is
        # applied to a single line. Run them against the full source instead.
        if _is_multiline_pattern(bp.pattern):
            for match in re.finditer(bp.pattern, code, re.MULTILINE | re.IGNORECASE):
                line_no = code[: match.start()].count("\n") + 1
                key = f"{bp.name}:{line_no}"
                if key in seen:
                    continue
                seen.add(key)
                found.append(_build_issue(bp, line_no, lines, code))
            continue

        for i, line in enumerate(lines, start=1):
            match = re.search(bp.pattern, line, re.IGNORECASE)
            if match:
                key = f"{bp.name}:{i}"
                if key in seen:
                    continue
                seen.add(key)

                # Format divisor hint for ZeroDivisionError
                description = bp.description
                suggestion = bp.suggestion

                # NEW: Add code context with line number
                code_context = format_code_snippet(code, [i], context_lines=2)

                found.append(
                    {
                        "type": bp.name,
                        "line": i,
                        "description": description,
                        "suggestion": suggestion,
                        "severity": bp.severity,
                        "code_snippet": line.strip()[:120],
                        "code_context": code_context,
                    }
                )

    if language == "Python":
        for issue in _run_python_analyzer(ast_analyze, code):
            key = f"{issue['type']}:{issue['line']}"
            if key not in seen:
                seen.add(key)
                found.append(issue)

    return found


# ── Dependency Extractor ───────────────────────────────────────────────────────
# Keyed by the same title-cased language names `detect_language` returns.
_DEP_PATTERNS: dict[str, str] = {
    "Python": r"^\s*(?:import|from)\s+([\w]+)",
    "JavaScript": (
        r'require\s*\(\s*["\']([^"\'./][^"\']*)["\']'
        r'|(?:import|export)\s+[^"\']*\s+from\s+["\']([^"\'./][^"\']*)["\']'
        r'|import\s+["\']([^"\'./][^"\']*)["\']'
    ),
    "TypeScript": (
        r'(?:import|export)\s+[^"\']*\s+from\s+["\']([^"\'./][^"\']*)["\']'
        r'|import\s+["\']([^"\'./][^"\']*)["\']'
    ),
    "Java": r"import\s+([\w]+)\.",
    "PHP": r'require(?:_once)?\s*\(\s*["\']([^"\'./][^"\']*)["\']',
    "Rust": r"extern\s+crate\s+([\w]+)|use\s+([\w]+)::",
}

_STDLIB_BY_LANG: dict[str, set[str]] = {
    "Python": {
        "os",
        "sys",
        "re",
        "json",
        "time",
        "math",
        "abc",
        "io",
        "logging",
        "pathlib",
        "typing",
        "collections",
        "itertools",
        "functools",
        "hashlib",
        "threading",
        "asyncio",
        "dataclasses",
        "unittest",
        "contextlib",
        "copy",
        "enum",
        "warnings",
    },
    "JavaScript": {
        "fs",
        "path",
        "http",
        "https",
        "url",
        "crypto",
        "events",
        "os",
        "util",
        "stream",
        "buffer",
        "child_process",
        "net",
    },
    "TypeScript": {
        "fs",
        "path",
        "http",
        "https",
        "url",
        "crypto",
        "events",
        "os",
        "util",
        "stream",
        "buffer",
        "child_process",
        "net",
    },
    "Java": {"java", "javax", "sun"},
    "PHP": set(),
    "Rust": {"std", "core", "alloc"},
}


def _npm_package_name(specifier: str) -> str:
    """Reduce a module specifier to its installable package name.

    `dotenv/config` -> `dotenv`; `@scope/pkg/sub` -> `@scope/pkg`.
    """
    parts = specifier.split("/")
    if specifier.startswith("@") and len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0]


def _extract_dependencies(code: str, language: str) -> list[str]:
    """Extract third-party dependency names from import/require statements.

    Returns a sorted, de-duplicated list so downstream vulnerability
    correlation and API responses stay deterministic.
    """
    pattern = _DEP_PATTERNS.get(language)
    if not pattern:
        return []

    stdlib = _STDLIB_BY_LANG.get(language, set())
    deps: set[str] = set()
    for match in re.finditer(pattern, code, re.MULTILINE):
        raw = next((g for g in match.groups() if g), None)
        if not raw:
            continue
        name = (
            _npm_package_name(raw) if language in ("JavaScript", "TypeScript") else raw
        )
        if name and name not in stdlib:
            deps.add(name)
    return sorted(deps)


# ── Suggestion Engine ──────────────────────────────────────────────────────────
def run_suggestions(code: str, language: str) -> dict:
    """Generate improvement suggestions for the provided source code.

    Args:
        code: The source code to analyse.
        language: The detected or selected programming language.

    Returns:
        Suggestion results including score, grade, and recommendations.
    """
    from .line_utils import (
        find_function_lines,
        find_lines_matching_pattern,
        find_undocumented_lines,
        format_code_snippet,
    )

    suggestions: list[dict] = []
    lines = code.splitlines()
    non_blank = [line for line in lines if line.strip()]

    # Cache commonly used regex checks
    has_try = bool(re.search(r"\btry\b", code))
    has_logging = bool(re.search(r"\blogging\b|\blogger\b", code))
    has_tests = bool(
        re.search(
            r"\btest_\w+|\bdef test|\bunittest\b|\bpytest\b|#\[test\]",
            code,
        )
    )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 1: Documentation Quality
    # ─────────────────────────────────────────────────────────────
    comment_ratio = sum(
        1
        for line in non_blank
        if line.strip().startswith(("#", "//", "/*", "*", "/**"))
    ) / max(len(non_blank), 1)
    if comment_ratio < 0.10:
        # Track undocumented code lines
        undocumented = find_undocumented_lines(code)
        sample_lines = undocumented[:5]  # Show first 5 examples

        suggestions.append(
            {
                "category": "Documentation",
                "description": "Less than 10% of lines are comments. Add docstrings/comments to explain intent.",
                "line_number": sample_lines[0] if sample_lines else None,
                "line_range": sample_lines,
                "code_context": (
                    format_code_snippet(code, sample_lines) if sample_lines else None
                ),
                "example": '"""Calculate the area of a circle given radius r."""',  # noqa: E501
                "priority": "medium",
            }
        )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 2: Function Length
    # ─────────────────────────────────────────────────────────────
    functions = find_function_lines(code, language)
    for func in functions:
        if func["length"] > 40:
            func_range = list(range(func["start_line"], func["end_line"] + 1))

            suggestions.append(
                {
                    "category": "Refactoring",
                    "description": f"Function '{func['name']}' is {func['length']} lines — consider splitting into smaller helpers.",
                    "line_number": func["start_line"],
                    "line_range": func_range,
                    "code_context": format_code_snippet(
                        code, [func["start_line"], func["end_line"]]
                    ),
                    "example": "def parse_input(raw): ...\ndef validate(data): ...\ndef process(validated): ...",  # noqa: E501
                    "priority": "high",
                }
            )
            break  # Only flag first long function

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 3: Magic Numbers
    # ─────────────────────────────────────────────────────────────
    magic_pattern = r"\b(?<![a-zA-Z_])[1-9]\d{1,}(?![a-zA-Z_])\b"
    magic_lines = find_lines_matching_pattern(code, magic_pattern)

    if magic_lines:
        sample_magic_lines = magic_lines[:5]  # Show first 5 occurrences

        suggestions.append(
            {
                "category": "Readability",
                "description": f"Magic numbers detected ({len(magic_lines)} occurrence(s)). Replace with named constants.",
                "line_number": magic_lines[0],
                "line_range": sample_magic_lines,
                "code_context": format_code_snippet(code, sample_magic_lines),
                "example": "MAX_RETRIES = 5\nTIMEOUT_SECONDS = 30",  # noqa: E501
                "priority": "medium",
            }
        )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 4: Error Handling
    # ─────────────────────────────────────────────────────────────
    if language == "Python" and not has_try:
        risky_patterns = [
            r"requests\.(get|post|put|delete)",
            r"open\s*\(",
            r"\.query\(|\.execute\(",
        ]
        risky_lines = []

        for pattern in risky_patterns:
            risky_lines.extend(find_lines_matching_pattern(code, pattern))

        risky_lines = sorted(set(risky_lines))

        if risky_lines:
            sample_risky = risky_lines[:5]
            suggestions.append(
                {
                    "category": "Error Handling",
                    "description": f"I/O operations detected ({len(risky_lines)} line(s)) with no try/except block.",
                    "line_number": risky_lines[0],
                    "line_range": sample_risky,
                    "code_context": format_code_snippet(code, sample_risky),
                    "example": "try:\n    data = json.loads(raw)\nexcept json.JSONDecodeError as e:\n    logger.error('Bad JSON: %s', e)",  # noqa: E501
                    "priority": "high",
                }
            )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 5: Type Hints
    # ─────────────────────────────────────────────────────────────
    if language == "Python":
        defs = re.findall(r"def\s+\w+\s*\(([^)]*)\)\s*:", code)
        unhinted = [d for d in defs if d.strip() and ":" not in d]

        if unhinted:
            # Find lines with functions without type hints
            func_def_lines = find_lines_matching_pattern(
                code, r"def\s+\w+\s*\([^)]*\)\s*:"
            )

            suggestions.append(
                {
                    "category": "Type Safety",
                    "description": f"{len(unhinted)} function(s) missing type annotations.",
                    "line_number": func_def_lines[0] if func_def_lines else None,
                    "line_range": func_def_lines[:5] if func_def_lines else None,
                    "code_context": (
                        format_code_snippet(code, func_def_lines[:3])
                        if func_def_lines
                        else None
                    ),
                    "example": "def greet(name: str, age: int) -> str:\n    return f'Hello {name}, age {age}'",  # noqa: E501
                    "priority": "medium",
                }
            )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 6: Tests
    # ─────────────────────────────────────────────────────────────
    if not has_tests:
        suggestions.append(
            {
                "category": "Testing",
                "description": "No tests detected. Unit tests catch regressions early.",
                "line_number": None,
                "line_range": None,
                "code_context": None,
                "example": "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0",  # noqa: E501
                "priority": "high",
            }
        )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 7: Logging
    # ─────────────────────────────────────────────────────────────
    if language == "Python":
        print_lines = find_lines_matching_pattern(code, r"\bprint\s*\(")

        if print_lines and not has_logging:
            sample_print = print_lines[:3]
            suggestions.append(
                {
                    "category": "Observability",
                    "description": f"Using `print()` instead of structured logging ({len(print_lines)} line(s)).",
                    "line_number": print_lines[0],
                    "line_range": sample_print,
                    "code_context": format_code_snippet(code, sample_print),
                    "example": "import logging\nlogger = logging.getLogger(__name__)\nlogger.info('Processing %d items', n)",
                    "priority": "medium",
                }
            )

    # ─────────────────────────────────────────────────────────────
    # SUGGESTION 8: Environment Variables (JS/TS)
    # ─────────────────────────────────────────────────────────────
    if language in ("JavaScript", "TypeScript"):
        env_lines = find_lines_matching_pattern(code, r"process\.env\.\w+")
        has_validation = bool(re.search(r"dotenv|zod|\.env", code))

        if env_lines and not has_validation:
            sample_env = env_lines[:3]
            suggestions.append(
                {
                    "category": "Configuration",
                    "description": f"Environment variables accessed without validation ({len(env_lines)} line(s)).",
                    "line_number": env_lines[0],
                    "line_range": sample_env,
                    "code_context": format_code_snippet(code, sample_env),
                    "example": "import { z } from 'zod';\nconst env = z.object({ PORT: z.string() }).parse(process.env);",  # noqa: E501
                    "priority": "medium",
                }
            )

    # std::endl Performance (only if in a file with loops)
    if language == "C++":
        if re.search(r"<<\s*(std::)?endl\b", code) and re.search(
            r"\b(for|while)\b", code
        ):
            suggestions.append(
                {
                    "category": "Performance",
                    "description": "Code contains both a loop and `std::endl`. If `std::endl` is used inside the loop, it flushes the buffer on every iteration, severely degrading performance.",
                    "example": "std::cout << value << '\\n';",
                    "priority": "medium",
                }
            )

    # Score
    # Score calculation
    deductions = sum(
        {"high": 15, "medium": 7, "low": 3}.get(s["priority"], 5) for s in suggestions
    )
    score = max(0, min(100, 100 - deductions))

    if score >= 90:
        grade, next_step = "A", "Excellent code! Consider adding integration tests."
    elif score >= 75:
        grade, next_step = "B", "Good work. Address the medium-priority items next."
    elif score >= 60:
        grade, next_step = "C", "Solid foundation. Focus on error handling and testing."
    elif score >= 40:
        grade, next_step = (
            "D",
            "Needs significant improvement — start with the high-priority items.",
        )
    else:
        grade, next_step = (
            "F",
            "Major issues detected. Refactor with error handling, tests, and type safety.",
        )

    return {
        "suggestions": suggestions,
        "overall_score": score,
        "grade": grade,
        "next_step": next_step,
        "dependencies": _extract_dependencies(code, language),
    }


# ── Explanation Engine ─────────────────────────────────────────────────────────
def run_explanation(code: str, language: str) -> dict:
    """Generate a plain-English explanation of the provided source code.

    Args:
        code: The source code to analyse.
        language: The detected or selected programming language.

    Returns:
        A structured explanation summary with key insights.
    """

    lines = code.splitlines()
    non_blank = [line for line in lines if line.strip()]
    complexity = estimate_complexity(code)
    cyclomatic_complexity, complexity_risk = calculate_cyclomatic_complexity(
        code, language
    )

    func_names = re.findall(
        r"def\s+(\w+)\s*\(|function\s+(\w+)\s*\(|(\w+)\s*=\s*\(.*\)\s*=>|\bfn\s+(\w+)\s*\(",
        code,
    )
    funcs = [next(n for n in grp if n) for grp in func_names]

    class_names = re.findall(r"class\s+(\w+)", code)

    imports = re.findall(
        r"import\s+([\w,\s]+)|from\s+(\w+)\s+import|\buse\s+([\w:]+)|require(_once)?\s*\(|include(_once)?\s*\(",
        code,
    )
    import_count = len(imports)

    has_loops = bool(re.search(r"\bfor\b|\bwhile\b", code))
    has_conditions = bool(re.search(r"\bif\b|\belif\b|\bswitch\b", code))
    has_recursion = any(
        f and re.search(rf"\b{f}\s*\(", code.replace(f"def {f}", "")) for f in funcs
    )

    key_points = [
        f"Written in **{language}** — {len(non_blank)} non-blank lines of code.",
    ]
    if funcs:
        key_points.append(
            f"Defines {len(funcs)} function(s): `{'`, `'.join(funcs[:5])}`{'...' if len(funcs) > 5 else ''}."
        )
    if class_names:
        key_points.append(
            f"Contains {len(class_names)} class(es): `{'`, `'.join(class_names[:3])}`."
        )
    if import_count:
        key_points.append(
            f"Imports {import_count} module(s) — external dependencies present."
        )
    if has_loops:
        key_points.append("Contains loop(s) — iterative data processing detected.")
    if has_conditions:
        key_points.append("Contains conditional logic — branching control flow.")
    if has_recursion:
        key_points.append(
            "⚠ Recursive call detected — ensure a proper base case exists."
        )

    # Summary by complexity
    summaries = {
        "Beginner": f"A short {language} snippet ({len(non_blank)} lines) that performs a focused task. Good starting point for learners.",
        "Intermediate": f"A {language} module with {len(funcs)} function(s) and moderate complexity. Demonstrates solid programming fundamentals.",
        "Advanced": f"A well-structured {language} codebase with {len(class_names)} class(es) and {len(funcs)} function(s). Shows advanced design patterns.",
        "Expert": f"A large-scale {language} system ({len(lines)} lines). Expert-level architecture with significant abstraction layers.",
    }

    return {
        "language": language,
        "summary": summaries.get(complexity, f"A {language} code snippet."),
        "key_points": key_points,
        "complexity": complexity,
        "line_count": len(lines),
        "function_count": len(funcs),
        "class_count": len(class_names),
        "cyclomatic_complexity": cyclomatic_complexity,
        "complexity_risk": complexity_risk,
    }


@dataclass
class Issue:
    type: str
    line: int | None
    description: str
    suggestion: str | None = None
    severity: str | None = None
    code_snippet: str | None = None


@dataclass
class DebugResult:
    issues: list[Issue]
    summary: str | None = None


def debug_code(code: str, language: str = "Python") -> DebugResult:
    """Lightweight AST-based analyzer used by tests.

    Produces `Issue` objects for syntax errors, division by zero, out-of-range
    constant indexes and simple type-mismatch additions.
    """
    issues: list[Issue] = []

    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        issues.append(
            Issue(
                type="Syntax Error",
                line=e.lineno or 0,
                description=str(e),
                severity="error",
            )
        )
        return DebugResult(issues=issues, summary="Syntax error detected")

    # Track simple assignments to infer literal container lengths
    container_lengths: dict[str, int] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            # only simple name targets
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                val = node.value
                if isinstance(val, ast.List):
                    container_lengths[name] = len(val.elts)
                elif isinstance(val, ast.Constant) and isinstance(val.value, str):
                    container_lengths[name] = len(val.value)

    # Find issues
    for node in ast.walk(tree):
        # Division by zero literal
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            right = node.right
            if isinstance(right, ast.Constant) and right.value == 0:
                issues.append(
                    Issue(
                        type="ZeroDivisionError",
                        line=getattr(node, "lineno", None),
                        description="Division by literal zero detected.",
                        severity="error",
                    )
                )

        # Indexing with a constant that's out of bounds for a known container
        if isinstance(node, ast.Subscript):
            idx = node.slice
            target = node.value
            if (
                isinstance(idx, ast.Constant)
                and isinstance(idx.value, int)
                and isinstance(target, ast.Name)
            ):
                name = target.id
                if name in container_lengths:
                    length = container_lengths[name]
                    if idx.value >= length or idx.value < -length:
                        issues.append(
                            Issue(
                                type="Index Error Risk",
                                line=getattr(node, "lineno", None),
                                description=f"Index {idx.value} is out of range for '{name}' of length {length}.",
                                severity="warning",
                            )
                        )

        # Addition between incompatible constant types (e.g., str + int)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = node.left
            right = node.right
            if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
                if (isinstance(left.value, str) and isinstance(right.value, int)) or (
                    isinstance(left.value, int) and isinstance(right.value, str)
                ):
                    issues.append(
                        Issue(
                            type="Type Error Risk",
                            line=getattr(node, "lineno", None),
                            description="Possible string-integer concatenation detected.",
                            severity="warning",
                        )
                    )

    # Detect division via parameter passed zero: find functions with division by a parameter
    func_div_params: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            params = [arg.arg for arg in node.args.args]
            for sub in ast.walk(node):
                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Div):
                    if isinstance(sub.right, ast.Name) and sub.right.id in params:
                        func_div_params[node.name] = func_div_params.get(
                            node.name, set()
                        ) | {sub.right.id}

    # Check calls with literal zero for those functions
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fname = node.func.id
            if fname in func_div_params:
                for i, arg in enumerate(node.args):
                    if isinstance(arg, ast.Constant) and arg.value == 0:
                        # determine which parameter this maps to
                        try:
                            func_node = next(
                                f
                                for f in ast.walk(tree)
                                if isinstance(f, ast.FunctionDef) and f.name == fname
                            )
                            if i < len(func_node.args.args):
                                param_name = func_node.args.args[i].arg
                                if param_name in func_div_params[fname]:
                                    issues.append(
                                        Issue(
                                            type="ZeroDivisionError",
                                            line=getattr(node, "lineno", None),
                                            description=f"Literal 0 passed to parameter '{param_name}' of function '{fname}' which is used as divisor.",
                                            severity="error",
                                        )
                                    )
                        except StopIteration:
                            pass

    return DebugResult(issues=issues, summary=f"Found {len(issues)} issue(s)")


# ── Combined ───────────────────────────────────────────────────────────────────
def full_analysis(code: str, language_hint: str | None = None) -> dict:
    """Run the complete analysis pipeline for the provided source code.

    Args:
        code: The source code to analyse.
        language_hint: Optional language override hint.

    Returns:
        Combined explanation, debugging, and suggestion analysis results.
    """

    t0 = time.perf_counter()
    language = detect_language(code, language_hint)

    explanation = run_explanation(code, language)

    raw_issues = run_bug_detection(code, language)
    errors = [i for i in raw_issues if i["severity"] == "error"]
    warnings = [i for i in raw_issues if i["severity"] == "warning"]
    infos = [i for i in raw_issues if i["severity"] == "info"]
    issue_summary = (
        f"Found {len(raw_issues)} issue(s): {len(errors)} error(s), {len(warnings)} warning(s), {len(infos)} info."
        if raw_issues
        else "✅ No issues detected!"
    )
    debugging = {
        "issues": raw_issues,
        "summary": issue_summary,
        "clean": len(raw_issues) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "info_count": len(infos),
        "code": code,
    }

    sugg = run_suggestions(code, language)

    elapsed_ms = (time.perf_counter() - t0) * 1000

    return {
        "provider": "rule-based",
        "model": "qyverix-engine-v3",
        "explanation": explanation,
        "debugging": debugging,
        "suggestions": sugg,
        "analysis_time_ms": round(elapsed_ms, 2),
        "mode": "rule-based",
        "optimized_version": None,
    }


def _merge_explanation(rule_explanation: dict, llm_explanation: dict | None) -> dict:
    """Layer LLM insight onto the rule-based explanation without breaking schema."""
    merged = dict(rule_explanation)
    if not isinstance(llm_explanation, dict):
        return merged

    key_points = list(merged.get("key_points") or [])
    llm_summary = llm_explanation.get("summary")
    if isinstance(llm_summary, str) and llm_summary.strip():
        insight = f"LLM insight: {llm_summary.strip()}"
        if insight not in key_points:
            key_points.append(insight)

    llm_points = llm_explanation.get("key_points") or []
    if isinstance(llm_points, list):
        for point in llm_points:
            if isinstance(point, str) and point.strip() and point not in key_points:
                key_points.append(point.strip())

    beginner_tip = llm_explanation.get("beginner_tip")
    if isinstance(beginner_tip, str) and beginner_tip.strip():
        tip = f"Beginner tip: {beginner_tip.strip()}"
        if tip not in key_points:
            key_points.append(tip)

    merged["key_points"] = key_points
    return merged


def _merge_suggestions(rule_suggestions: dict, llm_suggestions: dict | None) -> dict:
    """Append LLM suggestions onto the rule-based suggestions list."""
    merged = dict(rule_suggestions)
    suggestions = list(merged.get("suggestions") or [])
    if not isinstance(llm_suggestions, dict):
        return merged

    llm_items = llm_suggestions.get("suggestions") or []
    if isinstance(llm_items, list):
        for item in llm_items:
            if not isinstance(item, dict):
                continue
            title = item.get("title") or "AI Suggestion"
            reason = item.get("reason") or title
            after = item.get("after")
            before = item.get("before")
            example = after if isinstance(after, str) and after.strip() else None
            if example is None and isinstance(before, str) and before.strip():
                example = before
            suggestions.append(
                {
                    "category": "AI Suggestion",
                    "description": f"{title}: {reason}" if title != reason else reason,
                    "line_number": None,
                    "line_range": None,
                    "code_context": before if isinstance(before, str) else None,
                    "example": example,
                    "priority": "medium",
                }
            )

    next_steps = llm_suggestions.get("next_steps") or []
    if isinstance(next_steps, list) and next_steps:
        first = next((s for s in next_steps if isinstance(s, str) and s.strip()), None)
        if first and not merged.get("next_step"):
            merged["next_step"] = first.strip()
        elif first:
            # Prefer keeping the rule next_step; surface LLM next steps as a suggestion.
            suggestions.append(
                {
                    "category": "AI Suggestion",
                    "description": f"Next step: {first.strip()}",
                    "line_number": None,
                    "line_range": None,
                    "code_context": None,
                    "example": None,
                    "priority": "low",
                }
            )

    merged["suggestions"] = suggestions
    return merged


async def hybrid_analysis(code: str, language_hint: str | None = None) -> dict:
    """Run rule-based analysis, optionally enriching with structured LLM output.

    Always keeps deterministic debugging issues from the rule engine. When the
    LLM is enabled and succeeds, explanation/suggestions are enriched and an
    optimized_version may be attached. On any LLM failure the request degrades
    to rule-only results with mode=\"degraded\" (never raises to the caller).
    """
    base = full_analysis(code, language_hint)

    if not llm_analysis_client.enabled:
        base["mode"] = "rule-based"
        return base

    try:
        llm_result = await llm_analysis_client.analyze_code_structured(
            code, base["explanation"]["language"]
        )
    except LLMAnalysisError as exc:
        logger.warning("hybrid_analysis_degraded detail=%s", str(exc))
        base["mode"] = "degraded"
        return base
    except Exception as exc:  # noqa: BLE001 — never crash /analyze on LLM errors
        logger.warning("hybrid_analysis_unexpected_error detail=%s", str(exc))
        base["mode"] = "degraded"
        return base

    # Keep rule-based debugging.issues; enrich explanation/suggestions only.
    base["provider"] = llm_analysis_client.provider_name
    base["model"] = llm_analysis_client.model
    base["mode"] = "hybrid"
    base["explanation"] = _merge_explanation(
        base["explanation"], llm_result.get("explanation")
    )
    base["suggestions"] = _merge_suggestions(
        base["suggestions"], llm_result.get("suggestions")
    )
    optimized = llm_result.get("optimized_version")
    base["optimized_version"] = (
        optimized if isinstance(optimized, str) and optimized.strip() else None
    )
    return base
