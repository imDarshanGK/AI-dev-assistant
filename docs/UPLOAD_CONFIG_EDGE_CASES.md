# Upload Config Service — Edge Case Reference

This document maps every known edge case in file-upload validation to the exact code that handles it. It is intended for client implementors and contributors extending the upload feature.

**Routes:** `GET /upload/`, `POST /upload/validate`
**Source:** [`backend/app/utils/upload_config.py`](../backend/app/utils/upload_config.py), [`backend/app/utils/file_validator.py`](../backend/app/utils/file_validator.py), [`backend/app/routers/upload_file.py`](../backend/app/routers/upload_file.py)

---

## Protocol

Uploads are validated, not stored — `POST /upload/validate` reads the entire file into memory, checks its size, extension, and MIME type, and returns a JSON summary. Nothing is written to disk by this router.

Validation runs in a fixed order inside `upload_file()`:

1. **Size** — `await file.read(max_file_size + 1)` reads up to `max_file_size + 1` bytes and rejects `filesize > max_file_size` (checked in the router, before anything in `file_validator` runs).
2. **Extension** — `validate_file_extension()` (non-string/NUL/missing extension, blocked final extension or blocked earlier suffix in a multi-suffix name, then allow-list).
3. **MIME type** — `validate_mime_type()`, using `python-magic` to sniff the actual bytes against `get_allowed_mimes(ext)`.

Because size is checked first, a file that is both oversized *and* has a blocked extension reports `413`, never `415` — the `try`/`except ValueError` in the router only wraps the extension/MIME checks, not the size check.

`GET /upload/` returns the live config (`max_file_size_MB`, `blocked_extensions`, `allowed_extensions`, `allowed_mime_types`) unauthenticated — it is a public reference endpoint, not something session-scoped.

---

## Edge Cases by Category

### File Size Edge Cases

- **Exactly `max_file_size` (5 MB)**
  - *Behavior:* The check is `filesize > max_file_size`, a strict greater-than. A file of exactly 5,242,880 bytes is accepted; only 5,242,881 bytes and above trigger `413`.

- **Bounded read of `max_file_size + 1` bytes before the size check**
  - *Behavior:* `filecontent = await file.read(max_file_size + 1)` reads at most `5,242,881` bytes from the upload stream before `filesize` is checked, bounding per-request validator buffer growth without relying on `Content-Length` headers (though FastAPI/Starlette multipart parsing may still spool the incoming multipart body before handler execution).

- **Zero-byte file**
  - *Behavior:* `0 > max_file_size` is `False`, so an empty file always clears the size check. It then reaches MIME sniffing, where `python-magic` identifies empty content as an empty-file MIME type (e.g. `application/x-empty` or `inode/x-empty`, depending on the installed libmagic version) — not present in any extension's `ALLOWED_MIME_TYPES` list — so empty files are rejected at the MIME stage with `"invalid_mime"`, not with a dedicated "empty file" message.

---

### Extension Edge Cases

- **No extension at all (or trailing dot)**
  - *Behavior:* `_clean_filename()` strips leading/trailing whitespace and `_filename_suffixes()` lowercases every entry from `Path(...).suffixes`. `get_file_extension()` returns `suffixes[-1] if suffixes else ""`, which is `""` for filenames without a suffix (e.g. `"README"`, `"file."`, or `"file.py."`, because a trailing dot clears `Path.suffixes`). `validate_file_extension()` checks `if not extension` first and raises `"invalid_extension"` before any block-list or allow-list lookup runs.

- **Extension and double-extension suffix casing are normalized consistently**
  - *Behavior:* Both `get_file_extension()` and `has_double_extension()` derive suffixes through `_filename_suffixes()`, which lowercases **every** suffix (`[suffix.lower() for suffix in Path(_clean_filename(filename)).suffixes]`), and `is_extension_blocked()` / `is_extension_allowed()` normalize lookups via `normalize_extension()`. As a result, `"TEST.PY"` normalizes to `".py"` and is accepted, while `"malware.EXE.py"` produces `[".exe", ".py"]` and is rejected by `has_double_extension()` with `"blocked_file"` (`"Executable files are not allowed."`) just like `"malware.exe.py"`.

- **Double extension only checks earlier suffixes against `BLOCKED_EXTENSIONS`, not against non-allowed extensions**
  - *Behavior:* `has_double_extension()` inspects `suffixes[:-1]` via `is_extension_blocked(extension)` and returns `True` only if at least one earlier suffix is in `BLOCKED_EXTENSIONS`. A name like `"archive.zip.py"` or `"report.v1.2.py"` has earlier suffixes outside `BLOCKED_EXTENSIONS`, so it is not flagged as a blocked double extension and its final extension (`.py`) passes the allow-list (still subject to MIME sniffing against `.py`'s allowed MIME types).

- **Single-suffix filenames short-circuit or skip the double-extension check**
  - *Behavior:* In `validate_file_extension()`, `is_extension_blocked(extension)` runs before `has_double_extension(filename)`, so blocked single-extension filenames (e.g. `"run.exe"` or `"RUN.EXE"`) are rejected immediately. For non-blocked single-suffix filenames, `has_double_extension()` returns `False` as soon as `len(suffixes) <= 1`.

- **Filename with no stem, only a leading-dot suffix (`".py"`)**
  - *Behavior:* `Path(".py").suffixes` is `[]` (a leading dot with no stem is parsed as a dotfile stem rather than an extension), so `_filename_suffixes(".py")` is empty, `get_file_extension(".py")` returns `""`, and the file is rejected with `"invalid_extension"`.

---

### MIME Type Edge Cases

- **`.txt`, `application/octet-stream`, and `text/plain` are accepted for almost every extension**
  - *Behavior:* `ALLOWED_MIME_TYPES` lists `"text/plain"` for all allowed extensions and `"application/octet-stream"` for `.py`, `.java`, and `.cpp` — the generic fallbacks `python-magic` returns for plain-text or unrecognized binary content (while `.txt` accepts only `"text/plain"`). In practice this means a file with a `.py` extension containing arbitrary plain text that isn't valid Python still passes MIME validation, because libmagic cannot distinguish "plain text" from "plain text that happens to be Python." The MIME check meaningfully rejects binary/structured formats (e.g. a PDF or PNG renamed to `.py`), not language mismatches within plain text.

- **MIME allow-list lookup normalizes `ext` and raises `ValueError` for unmapped extensions**
  - *Behavior:* `ALLOWED_MIME_TYPES` entries are deduplicated at import time via `_unique_mimes()`, and `validate_mime_type()` looks up allowed MIME types through `get_allowed_mimes(ext)` (which strips/lowercases `ext` and validates its format). Passing `None` or an extension outside `ALLOWED_EXTENSIONS` directly to `validate_mime_type()` raises `ValueError` with `"invalid_extension"` rather than `KeyError`. Calling `validate_file()` is still required when you also need filename/double-extension validation.

---

### Filename Edge Cases

- **Empty or whitespace-only filename (`filename=""` or `"   "`)**
  - *Behavior:* A multipart part with an empty or whitespace-only `filename` reaches `validate_file_extension()`, where `_clean_filename()` strips whitespace and `get_file_extension()` returns `""`, rejecting the upload with `"invalid_extension"` (`415`).

- **Non-string (`filename=None`) or NUL-byte (`"\x00"`) filenames raise `ValueError`**
  - *Behavior:* `_clean_filename()` rejects any non-`str` input (such as `None` or an integer) as well as any filename containing a NUL byte (`"\x00"`) by raising `ValueError` with `"invalid_extension"`. Direct callers therefore receive a predictable `ValueError` rather than `TypeError`, and the router maps any such failure to `415` (while multipart parts that omit `filename=` altogether are still rejected earlier by FastAPI request validation with `422`).

- **Path-like or traversal filenames are not stripped or sanitized**
  - *Behavior:* `_clean_filename()` strips surrounding whitespace and rejects NUL bytes, and `_filename_suffixes()` inspects only the suffixes of the final path component (`Path(...).suffixes`); directory prefixes and `..` segments (e.g. `"../src/helper.py"`) are neither rejected nor stripped. This is safe for `/upload/validate` because the router never writes files to disk or resolves `filename` on the filesystem, **and** the router echoes the original unstripped `file.filename` verbatim in the JSON response — any future caller that persists uploads or displays filenames in unsafe sinks must sanitize paths independently.

---

## Known Limitations

| Limitation | Detail |
|---|---|
| **Non-blocked intermediate suffixes and path prefixes are allowed** | `has_double_extension()` only blocks earlier suffixes present in `BLOCKED_EXTENSIONS` (case-insensitively), and `_filename_suffixes()` ignores leading directory components. Names like `"archive.zip.py"` or `"../app.py"` pass filename validation when the final suffix is allowed and the bytes match its MIME list; callers that persist files must still sanitize paths (`Path(name).name`) themselves. |
| **Content-mismatch detection is weak by design** | Because `text/plain` (and, for `.py`/`.java`/`.cpp`, `application/octet-stream`) is accepted for code extensions, MIME validation catches wrong *formats* (structured binary files such as PDFs or executables misnamed as source) but not wrong *languages* (e.g. a `.txt` renamed to `.py`, or vice versa, when the content is plain ASCII). |
| **No content-based malware/static-analysis scanning** | Validation is limited to extension allow/block lists and libmagic MIME sniffing — there is no AST parse, signature scan, or heuristic malware check of file contents beyond what `python-magic` infers from magic bytes. |
| **Config is process-wide and unauthenticated to read** | `GET /upload/` exposes the full validation config to any caller. This is intended as a discovery endpoint for clients, but it also discloses the exact allow/block lists and MIME map being enforced. |

## Observability

Upload configuration access and validation expose the following Prometheus metrics:

- `qyverixai_upload_config_operations_total`
- `qyverixai_upload_config_operation_duration_seconds`

Both use bounded `operation` and `outcome` labels. Operations cover configuration
reads, upload reads, size checks, extension checks and MIME checks.

Metrics respect `METRICS_ENABLED`. Routine operation logs use DEBUG level;
unexpected errors use WARNING level. Instrumentation does not include raw
filenames, file contents or exception messages in its logs or metric labels.

Validation order, accepted file types, size limits and API responses are unchanged.
