# Frontend Security Utils — Behavior and Edge-Case Reference

This document describes the actual behavior, input handling, limits, and failure modes of the frontend security helpers.

Implementation: [`frontend/security-utils.js`](../frontend/security-utils.js)

Related automated tests:
- [`frontend/tests/security-utils.test.mjs`](../frontend/tests/security-utils.test.mjs)
- [`frontend/tests/render-security.test.mjs`](../frontend/tests/render-security.test.mjs)

Manual checks: [`docs/SECURITY_MANUAL_TEST_CHECKLIST.md`](./SECURITY_MANUAL_TEST_CHECKLIST.md)

## 1. Scope and important distinction

The helpers in `security-utils.js` serve different purposes. They should not all be treated as HTML sanitizers.

| Helper | Purpose |
|---|---|
| `escHtml` | Escapes text for insertion into an HTML text or quoted-attribute context |
| `sanitizeClientCode` | Removes NUL bytes and a limited ANSI escape sequence pattern from code text |
| `safePriorityClass` | Restricts priority values to known CSS class names |
| `safeSeverityClass` | Restricts severity values to known CSS class names |
| `safeCssToken` | Restricts a value to a simple CSS-token character set |
| `safeHistoryId` | Converts and validates a positive finite numeric identifier |
| `normalizeStoredEntry` | Rebuilds a stored-history entry using an allowlisted set of fields |
| `renderMarkdown` | Escapes input, then supports two small Markdown-like formatting patterns |
| `buildStoredListItemHtml` | Builds a history/favorite list item's HTML |
| `buildIssueCardHtml` / `buildSuggestCardHtml` | Builds cards with allowlisted classes and escaped displayed text |
| `bindStoredListNavigation` | Adds click and keyboard navigation to stored list items |
| `bindKeyboardShortcuts` | Registers declarative keyboard shortcuts and returns cleanup |

**Important:** HTML escaping does not make a value safe for JavaScript, CSS, URLs, unquoted attributes, or every possible HTML context. Use the correct output handling for the destination context.

## 2. HTML escaping

### `escHtml(value)`

Converts the input using `String(value ?? '')`, then escapes these characters:

| Input | Output |
|---|---|
| `&` | `&amp;` |
| `<` | `&lt;` |
| `>` | `&gt;` |
| `"` | `&quot;` |
| `'` | `&#39;` |

Examples:

```js
SEC.escHtml('<script>alert(1)</script>');
// '&lt;script&gt;alert(1)&lt;/script&gt;'

SEC.escHtml(`Tom & "Jerry"`);
// 'Tom &amp; &quot;Jerry&quot;'

SEC.escHtml(null);
// ''

SEC.escHtml(undefined);
// ''

SEC.escHtml(42);
// '42'
```

Behavior and caveats:

- `null` and `undefined` become an empty string.
- Other values are converted using JavaScript's `String()` conversion.
- Escaping is performed in an order that escapes ampersands before introducing HTML entities.
- Calling the function twice double-escapes existing entities. For example, `&lt;` becomes `&amp;lt;`.
- An object whose string conversion throws can cause the function to throw.
- The function does not decode HTML entities.

Use this helper when inserting untrusted text into an appropriate HTML text or quoted-attribute context. Do not use it as a substitute for URL validation, JavaScript escaping, CSS escaping, or DOM-safe APIs.

## 3. Code-text cleanup

### `sanitizeClientCode(value)`

Converts the input with `String(value)`, then:

1. Removes NUL (`\x00`) characters.
2. Removes ANSI CSI sequences matching:

```regex
\x1b\[[0-9;]*[A-Za-z]
```

Examples:

```js
SEC.sanitizeClientCode('a\x00b');
// 'ab'

SEC.sanitizeClientCode('\x1b[31mred\x1b[0m');
// 'red'

SEC.sanitizeClientCode('<script>alert(1)</script>');
// '<script>alert(1)</script>'
```

Important limitations:

- This is code-text cleanup, not HTML or XSS sanitization.
- HTML tags and payload-like strings are intentionally preserved as code text.
- It only removes the ANSI pattern shown above; it is not a complete ANSI terminal escape parser.
- `null` becomes `"null"` and `undefined` becomes `"undefined"` because the function uses `String(value)`.
- Other control characters are not generally removed.

Do not render its output as trusted HTML. Escape it separately when displaying it in an HTML context.

## 4. CSS class and token validation

### `safePriorityClass(priority)`

Allowed values:

- `high`
- `medium`
- `low`

The input is converted using `String(priority || '')` and lowercased. Unsupported values return `medium`.

```js
SEC.safePriorityClass('HIGH'); // 'high'
SEC.safePriorityClass('low');  // 'low'
SEC.safePriorityClass('urgent'); // 'medium'
SEC.safePriorityClass(''); // 'medium'
```

The function does not trim whitespace. For example, `' high '` falls back to `medium`.

### `safeSeverityClass(severity)`

Allowed values:

- `error`
- `warning`
- `info`

Unsupported values return `info`.

```js
SEC.safeSeverityClass('ERROR'); // 'error'
SEC.safeSeverityClass('warning'); // 'warning'
SEC.safeSeverityClass('<script>'); // 'info'
```

Like the priority helper, it lowercases but does not trim the input.

### `safeCssToken(value, fallback)`

The function:

1. Converts `value || ''` to a string.
2. Trims leading and trailing whitespace.
3. Replaces each run of whitespace with `-`.
4. Accepts the result only if it matches:

```regex
^[a-z0-9_-]+$
```

If validation fails, it returns the supplied fallback.

```js
SEC.safeCssToken('Moderate', 'safe'); // 'Moderate'
SEC.safeCssToken('large screen', 'safe'); // 'large-screen'
SEC.safeCssToken('<img onerror=alert(1)>', 'safe'); // 'safe'
```

Caveats:

- The regular expression is case-insensitive, so uppercase letters are accepted.
- The fallback is returned as supplied; it is not validated by this helper.
- If no fallback is supplied and validation fails, the result is `undefined`.
- An empty value does not match the regular expression.

Use a trusted fallback when the returned value will be used in a CSS class or token.

## 5. History identifier validation

### `safeHistoryId(id)`

Converts the input with `Number(id)` and returns the result only if it is finite and greater than zero. Otherwise it returns `null`.

```js
SEC.safeHistoryId(42); // 42
SEC.safeHistoryId('42'); // 42
SEC.safeHistoryId(0); // null
SEC.safeHistoryId(-1); // null
SEC.safeHistoryId('abc'); // null
SEC.safeHistoryId(Infinity); // null
```

Important edge cases:

- It does not require an integer. A positive decimal is accepted.
- JavaScript numeric coercion applies: `true` becomes `1`, and `[5]` becomes `5`.
- `null`, an empty string, and whitespace-only strings convert to zero and are rejected.
- It does not check whether the identifier exists in stored history.

Callers should use the returned numeric value rather than trusting the original input.

## 6. Stored-history entry normalization

### `normalizeStoredEntry(entry)`

The function accepts a non-null object with an identifier that passes `safeHistoryId`. It returns a new object containing only these fields:

| Field | Normalization |
|---|---|
| `id` | Converted and validated by `safeHistoryId` |
| `code` | Preserved only if it is a string; otherwise `''` |
| `result` | Nullish values become `null`; other values are preserved |
| `lang` | String values are sliced to 64 characters; otherwise `'?'` |
| `ts` | String values are sliced to 64 characters; otherwise `''` |
| `preview` | String values are sliced to 120 characters; otherwise `''` |

Example:

```js
SEC.normalizeStoredEntry({
  id: '42',
  code: 'print("hello")',
  result: null,
  lang: 'Python',
  ts: '12:00',
  preview: 'print("hello")',
  unexpected: 'discarded'
});
```

The returned object has a numeric `id` and does not include `unexpected`.

Important limitations:

- A missing, invalid, zero, or negative ID causes the function to return `null`.
- Arrays are objects in JavaScript, but without a valid `id` they are rejected.
- Extra properties are discarded.
- `code` is not escaped, sanitized, or length-limited by this function.
- `result` is not recursively validated or escaped.
- The limits on `lang`, `ts`, and `preview` are character-slice limits, not byte limits.
- The function does not deduplicate entries.

Normalization is not a substitute for safe rendering.

## 7. Loading and saving history

### `loadStoredHistory(storageKey, storage)`

Loads JSON from the supplied storage object, or from global `localStorage` when no storage object is supplied.

Expected stored value: a JSON array of entries.

Behavior:

- Missing storage returns `[]`.
- Missing or empty stored content is treated as `[]`.
- Invalid JSON returns `[]`.
- A parsed non-array value returns `[]`.
- Array entries are passed through `normalizeStoredEntry`.
- Invalid entries are filtered out.
- Errors during storage access, parsing, or normalization inside the `try` block return `[]`.

Example with mock storage:

```js
const storage = {
  data: {},
  getItem(key) {
    return this.data[key] ?? null;
  },
  setItem(key, value) {
    this.data[key] = value;
  }
};

const entries = SEC.loadStoredHistory('qyx_history', storage);
```

Caveats:

- The function does not write normalized data back to storage.
- It does not deduplicate entries or enforce a total history-size limit.
- The default `localStorage` lookup occurs before the `try` block. Environments where accessing the global storage property itself throws may still throw.
- Passing a custom storage object is useful for tests and controlled callers.

### `saveStoredHistory(storageKey, entries, storage)`

Serializes `entries` with `JSON.stringify` and writes the result using `setItem`.

```js
SEC.saveStoredHistory('qyx_history', entries, storage);
```

Caveats:

- It does not normalize or validate entries before saving.
- It does not catch serialization or storage-write errors.
- If no storage object and no usable global `localStorage` are available, it does nothing.
- Circular values or unsupported serialization behavior can cause errors.
- Storage quota and browser security errors can propagate to the caller.

Callers should validate data before saving and handle failures where persistence is important.

## 8. Creating a stored entry

### `createStoredEntry({ code, result, lang, ts, preview })`

Creates a new entry with:

- `id`: `Date.now()`
- `code`: processed by `sanitizeClientCode`
- `result`: nullish values become `null`
- `lang`: converted using `String(lang || '?')`, then limited to 64 characters
- `ts`: converted using `String(ts || '')`, then limited to 64 characters
- `preview`: converted using `String(preview || '')`, limited to 120 characters, and newline characters replaced with spaces

Example:

```js
const entry = SEC.createStoredEntry({
  code: 'print("hello")',
  result: null,
  lang: 'Python',
  ts: '12:00',
  preview: 'print("hello")'
});
```

Caveats:

- The function expects an argument object. Calling it without one throws during destructuring.
- A missing `code` value is converted to the string `"undefined"` by `sanitizeClientCode`.
- Empty or otherwise falsy `lang`, `ts`, and `preview` values use their respective defaults.
- The ID uses the current millisecond timestamp. Two entries created within the same millisecond can receive the same ID.
- The preview limit is applied before newline replacement.
- The function does not validate or escape `result`.

## 9. Limited Markdown rendering

### `renderMarkdown(value)`

First calls `escHtml`, then converts two supported patterns:

- `**text**` becomes `<strong>text</strong>`.
- `` `text` `` becomes an inline `<code>` element with fixed styling.

Example:

```js
SEC.renderMarkdown('Use **bold** and `code`.');
```

Caveats:

- This is not a full Markdown parser.
- It does not implement headings, lists, links, images, fenced code blocks, or general Markdown syntax.
- HTML is escaped before the supported formatting replacements are applied.
- The function's generated `<strong>` and `<code>` tags are intentional output markup.
- The inline code style references CSS variables such as `--font-mono`, `--bg`, and `--border`.

Do not assume arbitrary Markdown features are supported.

## 10. Stored-list HTML

### `buildStoredListItemHtml(entry, options)`

Builds HTML for a history or favorite item.

Supported option:

```js
{ favorite: true }
```

When `favorite` is true, the item uses favorite-specific classes and a heart SVG. Otherwise it uses history-specific classes and displays the timestamp.

Displayed `lang`, `ts`, and `preview` values are escaped with `escHtml`.

Important caveats:

- `entry.id` is inserted directly into the `data-entry-id` attribute. The intended safe input is an entry with a normalized numeric ID.
- The function does not call `normalizeStoredEntry` itself.
- A null or undefined entry throws when its properties are accessed.
- The preview always receives an appended ellipsis, even when the preview is already short.
- The fixed heart SVG is trusted, static markup; it is not generated from user input.

### `buildHistoryItemHtml(entry)`

This is a deprecated one-argument alias for `buildStoredListItemHtml(entry)`. It remains available for compatibility and tests. Prefer the newer function name.

## 11. Issue and suggestion card HTML

### `buildIssueCardHtml(issue)`

Builds an issue card using:

- `safeSeverityClass(issue.severity)` for the severity class.
- `escHtml(issue.type)` for the displayed type.
- `escHtml(issue.description)` for the displayed description.

### `buildSuggestCardHtml(suggestion)`

Builds a suggestion card using:

- `safePriorityClass(suggestion.priority)` for the priority class.
- `escHtml(suggestion.description)` for the displayed description.

Caveats for both:

- Displayed text is escaped.
- Class values are restricted by the relevant allowlist helper.
- A null or undefined input object throws when its properties are accessed.
- Missing displayed fields are converted by `escHtml` to empty strings.
- These builders do not validate the full shape or business meaning of the supplied object.

## 12. Stored-list navigation

### `bindStoredListNavigation(listEl, loaderFn)`

Adds delegated click and keydown listeners to a list container.

Behavior:

- Clicks on descendants of an element with `data-entry-id` can trigger `loaderFn`.
- Enter and Space trigger the same loading behavior from the keyboard.
- The target item must be inside the supplied list container.
- The identifier is passed through `safeHistoryId` before the loader is called.
- Invalid identifiers are ignored.
- Space is prevented from performing its default action when a matching item is found.

Caveats:

- If `listEl` is missing or `loaderFn` is not a function, the function returns without registering listeners.
- It returns no cleanup function.
- Calling it more than once on the same list can register duplicate listeners.
- The loader receives a numeric ID.
- Loader errors are not caught by this helper.

## 13. Keyboard shortcut helpers

### `isEditableShortcutTarget(target)`

Returns true for a target whose direct `tagName` is `INPUT`, `TEXTAREA`, or `SELECT`, or whose `isContentEditable` property is exactly `true`.

It does not walk up the DOM tree to find an editable ancestor.

### `matchesKeyboardShortcut(event, shortcut)`

Matches `event.key` against `shortcut.key` without case sensitivity.

Supported modifier properties:

- `ctrl`
- `meta`
- `mod`
- `alt`
- `shift`

`mod: true` means either Ctrl or Meta is pressed. Otherwise Ctrl and Meta are checked separately against the shortcut configuration.

Unspecified modifiers are treated as false. Extra modifiers therefore prevent a match.

Examples:

```js
SEC.matchesKeyboardShortcut(
  { key: 'Enter', ctrlKey: true, metaKey: false, altKey: false, shiftKey: false },
  { key: 'Enter', mod: true }
); // true
```

Caveats:

- Matching uses `event.key`, not `event.code`.
- It does not normalize aliases such as `Esc` and `Escape`.
- It does not independently check `defaultPrevented`, repeat, or composition state; those checks are performed by `bindKeyboardShortcuts`.
- An empty string key can match an event whose key is also empty.

### `bindKeyboardShortcuts(target, shortcuts)`

Registers a `keydown` listener on the supplied event target and returns a function that removes that listener.

Each binding can include:

| Property | Meaning |
|---|---|
| `key` | Key to match |
| `ctrl` / `meta` | Exact Ctrl or Meta requirement when `mod` is not used |
| `mod` | Accept Ctrl or Meta |
| `alt` / `shift` | Modifier requirements |
| `handler` | Function called for the first matching shortcut |
| `allowInEditable` | Allows the shortcut while the direct event target is editable |
| `when` | Optional predicate that must return truthy |
| `preventDefault` | Set to `false` to avoid calling `event.preventDefault()` |
| `stopPropagation` | Truthy value calls `event.stopPropagation()` |

The listener ignores events that are:

- Already default-prevented.
- Repeated keydown events.
- In an active composition sequence.

Plain shortcuts skip editable targets by default. Set `allowInEditable: true` when a shortcut should work while typing.

Example:

```js
const unbind = SEC.bindKeyboardShortcuts(window, [
  {
    key: 'Enter',
    mod: true,
    allowInEditable: true,
    handler(event) {
      console.log('Shortcut activated');
    }
  }
]);

// Later, remove the registered listener.
unbind();
```

Important caveats:

- An invalid target throws a `TypeError`.
- A non-array `shortcuts` value is treated as an empty array.
- Bindings without a function-valued `handler` are skipped.
- The first matching binding wins; later bindings are not checked.
- A `when` callback that throws propagates its error.
- A shortcut handler that throws propagates its error.
- The supplied shortcuts array is retained by reference; mutating it later can affect subsequent key events.
- The cleanup function removes the listener registered by this call.

## 14. Request, response, and configuration boundaries

These utilities are frontend helpers, not an API request-validation layer.

- They do not define backend request-size limits, API rate limits, HTTP response-size limits, authentication, or authorization.
- They do not validate API response schemas or guarantee that server-provided objects have the expected shape.
- `normalizeStoredEntry` limits only the `lang`, `ts`, and `preview` string fields; it does not impose a total storage quota or a `code` size limit.
- `saveStoredHistory` can fail due to browser storage restrictions or quota exhaustion.
- The helpers do not configure Content Security Policy or replace server-side security controls.
- Storage data should be treated as untrusted, even when it was written by the application itself.

For backend request validation and API behavior, consult the relevant backend endpoint and schema implementation rather than assuming these frontend helpers enforce those constraints.

## 15. Recommended usage patterns

### Display untrusted text

```js
element.textContent = untrustedValue;
```

Prefer `textContent` when HTML formatting is not required.

If HTML output is required in an appropriate text or quoted-attribute context:

```js
element.innerHTML = SEC.escHtml(untrustedValue);
```

Do not use HTML escaping as a substitute for URL validation or JavaScript/CSS-context encoding.

### Handle stored history

```js
const entries = SEC.loadStoredHistory('qyx_history', storage);

const validEntries = entries
  .map(SEC.normalizeStoredEntry)
  .filter(Boolean);
```

The loader already normalizes entries. Re-normalizing is optional and should not be mistaken for deep validation of `result` or `code`.

### Handle persistence failures

```js
try {
  SEC.saveStoredHistory('qyx_history', entries, storage);
} catch (error) {
  console.error('Could not save history:', error);
}
```

### Clean up keyboard listeners

```js
const cleanup = SEC.bindKeyboardShortcuts(window, shortcuts);

// Call when the owning component or view is disposed.
cleanup();
```

## 16. Running the automated tests

From the frontend test directory:

```bash
cd frontend/tests
npm test
```

The test package runs the Node test runner against the security utility and render-security test files.

The manual browser checklist is available at [`docs/SECURITY_MANUAL_TEST_CHECKLIST.md`](./SECURITY_MANUAL_TEST_CHECKLIST.md).

## 17. Quick reference

| Concern | Correct helper / approach | Important limitation |
|---|---|---|
| HTML text escaping | `escHtml` | Not universal context encoding |
| Code-text cleanup | `sanitizeClientCode` | Does not remove HTML |
| Priority CSS class | `safePriorityClass` | Falls back to `medium` |
| Severity CSS class | `safeSeverityClass` | Falls back to `info` |
| CSS token | `safeCssToken` | Fallback is not validated |
| History ID | `safeHistoryId` | Positive decimals are accepted |
| Stored entry | `normalizeStoredEntry` | Does not deeply validate `result` |
| Stored history read | `loadStoredHistory` | Invalid data becomes an empty list or is filtered |
| Stored history write | `saveStoredHistory` | Write errors propagate |
| Markdown-like formatting | `renderMarkdown` | Supports only bold and inline code |
| Keyboard shortcuts | `bindKeyboardShortcuts` | Caller must invoke cleanup |

Keep this document aligned with the implementation and tests whenever the helper behavior changes.
