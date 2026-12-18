# Debugging Router Edge Cases

Reference notes for edge cases and contract behavior in `backend/app/routers/debugging.py` (`POST /debugging/`).

## Request & Validation Edge Cases

- **Missing, empty, or oversized `code` (`422`)** — The endpoint validates payloads against `CodeRequest`. As documented on the route, missing, empty, or `> 50,000`-character `code` values return HTTP `422`.
- **Optional `language` hint** — `req.language` is passed directly to `detect_language(req.code, req.language)` alongside `req.code`. The detected language is then forwarded to `run_bug_detection(req.code, lang)`.
- **Rate limiting (`429`)** — Requests are documented as rate-limited to **30 requests/minute per IP**. Callers receiving `429` should inspect the `Retry-After` header before retrying.

## Response Shape & Counting Edge Cases

- **Clean result (`issues == []`)** — When `run_bug_detection()` returns no issues:
  - `clean` is `true`
  - `summary` is `"✅ No issues detected!"`
  - `error_count`, `warning_count`, and `info_count` are all `0`
- **Issues found (`issues` non-empty)** — `clean` is `false` and `summary` uses the format:
  `Found <total> issue(s): <errors> error(s), <warnings> warning(s), <infos> info.`
- **Severity tallying** — Counts are computed using exact matches on `i["severity"]` for `"error"`, `"warning"`, and `"info"`. If an issue item ever carried a different severity string, it would still contribute to `len(issues)` and set `clean` to `false`, but would not increment any of the three severity counters.
- **Verbatim code echo** — The response `code` field returns `req.code` directly as received in the request payload.

## Error Handling

- **Unhandled exceptions (`500`)** — Unlike `explanation.py`, `debug()` does not wrap `detect_language()` or `run_bug_detection()` in a `try/except` block. Any exception raised by those service calls propagates directly as an unhandled `500 Internal Server Error` response.

## Documented Status Codes

| Status | Meaning |
| --- | --- |
| `200` | Analysis completed successfully |
| `422` | Validation error (`code` missing, empty, or exceeds 50,000 characters) |
| `429` | Rate limit exceeded (max 30 requests/minute per IP; check `Retry-After`) |
| `500` | Internal server error |
