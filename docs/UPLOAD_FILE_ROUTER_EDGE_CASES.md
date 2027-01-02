# Upload File Router Edge Cases

Reference notes for edge cases and contract behavior in
`backend/app/routers/upload_file.py`, registered in `backend/app/main.py`
with prefix `/upload`. Validation itself lives in
`backend/app/utils/file_validator.py` and `backend/app/utils/upload_config.py`.

The router exposes two endpoints:

| Endpoint | Purpose |
| --- | --- |
| `GET /upload/` | Public upload configuration |
| `POST /upload/validate` | Validate one uploaded file |

## What "upload" actually does

- **Validation only** — `POST /upload/validate` reads the file, checks its
  size, extension, and sniffed MIME type, and returns a small JSON summary.
  It does not store the file, return its contents, or run any analysis on
  it. Nothing is persisted server-side.
- **No authentication** — Neither endpoint declares an auth dependency, so
  both are reachable without an `Authorization` header.
- **No rate limiting** — The per-IP rate-limit middleware in `main.py` only
  applies to `/explanation/`, `/debugging/`, `/suggestions/`, `/analyze/`,
  and `/analyze/dependencies/audit`. `/upload/*` is not in that list, so
  upload requests are not counted against the 30 requests/minute limit
  (the `X-RateLimit-*` headers are still attached, with the full limit as
  the remaining count).

## `GET /upload/` — public configuration

Returns `200` with the current limits, built by `get_public_upload_config()`:

```json
{
  "max_file_size_MB": "5.00 MB",
  "blocked_extensions": [".exe", ".bat", ".cmd", ".sh", ".ps1", ".dll", ".scr", ".msi", ".apk"],
  "allowed_extensions": [".py", ".js", ".ts", ".java", ".cpp", ".txt"],
  "allowed_mime_types": { ".py": ["..."], ".js": ["..."] }
}
```

- `max_file_size_MB` is formatted with two decimals (`"5.00 MB"`), while the
  `413` error message uses no fixed precision (`"5.0 MB"` — see below).
- `.txt` is allowed even though the OpenAPI tag description in `main.py`
  lists only `.py`, `.js`, `.ts`, `.java`, `.cpp`. The config response, not
  the tag description, reflects the enforced allow-list.

## `POST /upload/validate` — request shape

- The file must be sent as multipart form data in a field named exactly
  `file`. A missing field (or a differently named one) fails FastAPI
  request validation with `422` before the handler runs; the handler's own
  `file is None` → `400 "No file uploaded"` branch is therefore not
  reachable through normal HTTP requests.
- Only one file is accepted per request; the parameter is a single
  `UploadFile`, not a list.
- The client-supplied `Content-Type` of the part is ignored. The MIME type
  is sniffed from the bytes with libmagic (`python-magic`), so renaming a
  PDF to `test.py` and declaring `text/x-python` still fails (see MIME
  checks below).

## Validation order

Checks run in this order, and the first failure wins:

1. **Read the whole body** — `await file.read()` loads the entire upload
   into memory before any size check. A read failure (`OSError`,
   `RuntimeError`, `ValueError`) or a non-bytes payload returns
   `400` with detail `"Failed to read uploaded file."`; internal error
   details are logged by type only, never leaked in the response.
2. **Size** — if the byte length exceeds `max_file_size`
   (5 × 1024 × 1024 = 5,242,880 bytes), the response is `413` with detail
   `"File size should not exceed 5.0 MB"`. Exactly 5 MiB passes this check
   (the comparison is strictly greater-than). Because size is checked
   before the extension, an oversized `.exe` gets `413`, not `415`.
   Note the limit is enforced only after the full body has been read into
   memory, so it does not bound memory use during the upload itself.
3. **Extension** — the filename is stripped of surrounding whitespace,
   suffixes are lower-cased (so `TEST.PY` is accepted), and then:
   - No extension at all (`README`, `.py` as a bare dotfile name, or a
     trailing dot like `file.py.`) → `415`,
     `"Unsupported file type. Allowed types: .py, .js, .ts, .java, .cpp, .txt"`.
   - A blocked final extension (`.exe`, `.bat`, `.cmd`, `.sh`, `.ps1`,
     `.dll`, `.scr`, `.msi`, `.apk`) → `415`,
     `"Executable files are not allowed."`.
   - A blocked extension anywhere before the final suffix also fails with
     the same message, so `virus.exe.py` and `malware.EXE.py` are rejected
     even though they end in `.py`. Non-blocked double extensions such as
     `archive.zip.py` are not rejected by this rule.
   - Any other unlisted extension (`.zip`, `.pdf`, `.md`, …) → `415` with
     the "Unsupported file type" message above.
   - A missing/non-string filename or one containing a NUL byte is treated
     as an unsupported type (`415`), not a `400`/`422`.
4. **MIME sniffing** — the detected type must be in the allow-list for the
   extension, otherwise `415` with detail
   `"Invalid MIME type detected. Detected MIME Type : <detected>"`
   (note the space before the colon). Per-extension allowances are wider
   than the canonical type: for example `.py`, `.java`, and `.cpp` also
   accept `text/plain` and `application/octet-stream`, `.ts` also accepts
   `video/mp2t` (libmagic commonly reports TypeScript as MPEG-TS), while
   `.txt` accepts only `text/plain` — binary content in a `.txt` file is
   rejected. An empty (0-byte) file passes the size and extension checks
   but its detected empty-file type is in no allow-list, so it fails here
   with `415`.

Any other unexpected validator failure (for example libmagic itself
raising) returns a clean `500` with detail
`"Unable to validate uploaded file."`, without internal details.

## Success response

A valid file returns `200` (not `201`):

```json
{
  "success": true,
  "filename": "test.py",
  "content_type": "text/x-python",
  "size": "0.01 KB"
}
```

- `filename` is echoed exactly as sent by the client, including any
  surrounding whitespace or original casing; only the validator's internal
  copy is stripped/lower-cased.
- `content_type` is the sniffed MIME type, which may differ from both the
  client-declared type and the extension's canonical type (a plain-text
  `.py` file can legitimately report `text/plain`).
- `size` is a human-readable string in KB with two decimals
  (`filesize / 1024`), so a maximum-size file reports `"5120.00 KB"`,
  never an MB value, and very small files can report `"0.00 KB"`.

## Observability

Every validation attempt records an outcome — `success`, `oversized`,
`invalid_file`, `missing_file`, or `error` — in the
`qyverixai_upload_file_validations_total` counter (with duration and, when
known, file-size histograms) and in a structured log line. Filenames and
file contents are not logged; rejected MIME types are logged as
`unapproved` rather than by name.

## Documented Status Codes

| Status | Meaning |
| --- | --- |
| `200` | Config returned (`GET /upload/`) or file validated (`POST /upload/validate`) |
| `400` | Uploaded file could not be read (`"Failed to read uploaded file."`) |
| `413` | File larger than 5 MiB (`"File size should not exceed 5.0 MB"`) |
| `415` | Blocked/unsupported extension or MIME mismatch (see messages above) |
| `422` | Multipart field `file` missing or malformed (FastAPI validation) |
| `500` | Unexpected validation failure (`"Unable to validate uploaded file."`) |
