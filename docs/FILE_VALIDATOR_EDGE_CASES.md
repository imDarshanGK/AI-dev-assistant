# File Validator Service — Edge Cases & Caveats

Module-level reference for the file validation helpers: what each function accepts, what it returns, and exactly how it fails. Intended for contributors calling the validator directly or extending the upload feature.

**Source:** [`backend/app/utils/file_validator.py`](../backend/app/utils/file_validator.py), [`backend/app/utils/upload_config.py`](../backend/app/utils/upload_config.py)
**Caller:** [`backend/app/routers/upload_file.py`](../backend/app/routers/upload_file.py) (`GET /upload/`, `POST /upload/validate`)

> Route-level behavior (size limits, HTTP status mapping, response shape) is covered in [`UPLOAD_CONFIG_EDGE_CASES.md`](UPLOAD_CONFIG_EDGE_CASES.md). This document covers the validator module itself; where the two overlap, this one stays brief and links back.

---

## Function contracts

| Function | Input | Returns on success | Raises |
|---|---|---|---|
| `get_file_extension(filename)` | `str` | Lower-cased final suffix, e.g. `".py"`; `""` if none | `ValueError` if `filename` is not a string or contains a NUL byte |
| `has_double_extension(filename)` | `str` | `True` only if an earlier suffix is in `BLOCKED_EXTENSIONS` (case-insensitive) | `ValueError` for a non-string/NUL filename |
| `validate_file_extension(filename)` | `str` | The lower-cased extension, e.g. `".py"` | `ValueError` (see messages below) |
| `detect_mime_type(file_content)` | `bytes`/`bytearray` | libmagic-detected MIME type string | `ValueError: File content must be bytes.` for other types; whatever `python-magic` raises for unreadable input |
| `validate_mime_type(ext, filecontent)` | extension `str`, `bytes`/`bytearray` | The detected MIME type | `ValueError` on mismatch or if `ext` has no MIME allow-list |
| `validate_file(filename, filecontent)` | `str`, `bytes` | The detected MIME type | `ValueError` from either stage |

- **Return values are load-bearing**: `validate_file()` passes the extension returned by `validate_file_extension()` into `validate_mime_type()`, and the upload router returns the MIME type from `validate_file()` as `content_type`.
- **Validation order is fixed**: extension first, MIME second. If the extension check raises, the file bytes are never sniffed, so a file that fails both checks always reports the extension error.
- **The validator has no size limit of its own.** The 5 MB cap (`max_file_size` in `upload_config.py`) is enforced by the router before `validate_file()` is called. Code that calls `validate_file()` directly gets no size protection and must check `len(filecontent)` itself. The whole file is passed in as in-memory `bytes`; there is no streaming variant.

---

## Extension rules

Checks run in this order inside `validate_file_extension()`:

1. **No extension** → `ValueError: Unsupported file type. Allowed types: .py, .js, .ts, .java, .cpp, .txt`
2. **Double extension with a blocked earlier suffix** → `ValueError: Executable files are not allowed.`
3. **Blocked final extension** → `ValueError: Executable files are not allowed.`
4. **Final extension not in the allow-list** → `ValueError: Unsupported file type. ...`

- **Allow-list** (`ALLOWED_EXTENSIONS`): `.py`, `.js`, `.ts`, `.java`, `.cpp`, `.txt`. It is derived from the keys of `ALLOWED_MIME_TYPES`, and the error message is built from the same list, so the two cannot drift apart.
- **Block-list** (`BLOCKED_EXTENSIONS`): `.exe`, `.bat`, `.cmd`, `.sh`, `.ps1`, `.dll`, `.scr`, `.msi`, `.apk`. The block-list only changes the error message: a blocked extension and a merely unlisted one (e.g. `.zip`, `.png`) are both rejected, but blocked ones say "Executable files are not allowed." while unlisted ones say "Unsupported file type."
- **Only the final suffix decides allow/block.** Earlier suffixes are inspected only against the block-list, so `archive.zip.py` passes the extension stage (`.zip` is in neither list) and is judged purely as a `.py` file.
- **All suffix casing is normalized.** Every suffix is lower-cased before comparison, so `TEST.PY` is accepted and `malware.EXE.py` is flagged as a double extension exactly like `virus.exe.py`. Leading/trailing whitespace in the filename is stripped before suffixes are read.
- **Names that look like they have an extension but don't** (all rejected by rule 1, because `Path(filename).suffix` is `""`):
  - `".py"` — a leading dot with no stem is a hidden file, not an extension.
  - `"file."` and `"file.py."` — a trailing dot removes the suffix entirely; even `file.py.` is treated as extensionless.
  - `"README"` — no dot at all.
- **Directory components are ignored.** Only the suffix of the final path component is read, so `dir/sub/file.py` validates exactly like `file.py`. The validator never sanitizes or rejects path-like names; it also never touches the filesystem, so this is only a concern for future code that persists uploads under the client-supplied name.

---

## MIME type rules

`validate_mime_type()` sniffs the actual bytes with `python-magic` (libmagic) and checks the result against `ALLOWED_MIME_TYPES[ext]`.

- **The client-supplied `Content-Type` is never consulted.** The router does not pass it in, so declaring `text/x-python` for a PDF renamed to `.py` still fails: libmagic reports `application/pdf`, which is not in the `.py` list.
- **Mismatch message format is exact**: `Invalid MIME type detected. Detected MIME Type : <detected>` — note the space before the colon. Clients matching on this text should match the prefix `Invalid MIME type`, not the full string.
- **Allowed MIME types per extension** (from `upload_config.py`):

  | Extension | Accepted detected MIME types |
  |---|---|
  | `.py` | `text/x-python`, `application/x-python-code`, `text/plain`, `application/octet-stream` |
  | `.js` | `application/javascript`, `text/javascript`, `text/plain` |
  | `.ts` | `application/typescript`, `text/typescript`, `application/x-typescript`, `video/mp2t`, `text/plain` |
  | `.java` | `text/x-java-source`, `text/java`, `application/java`, `text/plain`, `application/octet-stream` |
  | `.cpp` | `text/x-c++src`, `text/x-c`, `application/x-c++`, `text/x-csrc`, `application/x-cplusplus`, `text/plain`, `application/octet-stream` |
  | `.txt` | `text/plain` only |

- **Easy-to-miss entries**:
  - `.ts` accepts `video/mp2t` because MPEG transport streams share the `.ts` extension and libmagic may report TypeScript source that way. A real MPEG-TS video renamed to `.ts` would pass this stage.
  - `.txt` is the strictest: only `text/plain`. Binary content in a `.txt` file is rejected, while the same bytes in a `.py`/`.java`/`.cpp` file can pass via `application/octet-stream`.
  - Because `text/plain` is accepted for every code extension, the MIME stage rejects wrong *formats* (PDF/PNG renamed as code), not wrong *languages* (plain-text JavaScript in a `.py` file passes).
- **Empty content always fails.** libmagic identifies zero bytes as an empty-file type (e.g. `application/x-empty` or `inode/x-empty`, depending on the libmagic version), which appears in no allow-list — so a 0-byte upload is rejected as an invalid MIME type, with no dedicated "empty file" message.
- **Calling `validate_mime_type()` directly is guarded.** The extension is stripped and lower-cased before lookup (`" .PY "` works), and an extension with no MIME allow-list raises the same `ValueError: Unsupported file type...` as the extension stage — no `KeyError`. Still prefer `validate_file()` so the filename itself is validated too.
- **Bad filename types raise `ValueError`, not `TypeError`.** A non-string filename (e.g. `None`) or one containing a NUL byte is rejected with the unsupported-type message, so the router maps it to `415` like any other validation failure.
- **Dependency caveat**: `file_validator.py` does `import magic` at module top level, and `detect_mime_type()` constructs a fresh `magic.Magic(mime=True)` on every call. `python-magic` needs the system libmagic library installed; if it is missing, importing the module (and therefore the upload router) fails at startup rather than degrading per-request. Detected MIME strings can also vary between libmagic versions, which is why the allow-lists carry several aliases per extension.
- **Logging**: `validate_mime_type()` logs at `DEBUG` on the `app.utils.file_validator` logger, but only names the detected type when it is approved; a rejected type is logged as `unapproved` (the exact type still appears in the error message returned to the caller).

---

## Examples

Through `POST /upload/validate` (multipart field `file`); the router maps validator `ValueError`s to `415` with the message as `detail`:

| Upload | Result |
|---|---|
| `test.py` containing `print('hello')` | `200`, `content_type` is the detected MIME type |
| `TEST.PY` containing Python source | `200` — final-extension casing is normalized |
| `archive.zip.py` containing Python source | `200` — only the final suffix is judged |
| `virus.exe` (any content) | `415`, `Executable files are not allowed.` |
| `virus.exe.py` containing Python source | `415`, `Executable files are not allowed.` (double extension) |
| `malware.EXE.py` containing Python source | `415`, `Executable files are not allowed.` (double-extension check is case-insensitive) |
| `test.py` containing `%PDF-1.4 ...` | `415`, `Invalid MIME type detected. Detected MIME Type : application/pdf` |
| `notes.txt` containing binary bytes | `415`, invalid MIME type (`.txt` accepts only `text/plain`) |
| `empty.py` (0 bytes) | `415`, invalid MIME type (empty-file type is in no allow-list) |
| `README` (no extension) | `415`, `Unsupported file type. Allowed types: .py, .js, .ts, .java, .cpp, .txt` |
| `file.py.` (trailing dot) | `415`, same "Unsupported file type" message |
| 6 MB `large.txt` | `413` from the router's size check, before the validator runs |

Direct calls:

```python
from app.utils.file_validator import validate_file

validate_file("main.py", b"print('hi')")        # returns detected MIME type, e.g. "text/plain"
validate_file("main.exe", b"MZ...")             # ValueError: Executable files are not allowed.
validate_file("main.py", b"%PDF-1.4 ...")       # ValueError: Invalid MIME type detected. Detected MIME Type : application/pdf
validate_file(None, b"print('hi')")             # ValueError: Unsupported file type. Allowed types: .py, .js, .ts, .java, .cpp, .txt
```

---

## Configuration constraints

- All lists and messages live in `backend/app/utils/upload_config.py` as plain module constants — there are no environment variables for the validator. Changing allowed/blocked extensions or MIME types means editing that file and restarting the process.
- `ALLOWED_EXTENSIONS` is derived from the keys of `ALLOWED_MIME_TYPES`, so adding an extension means adding one entry (with its MIME list) to `ALLOWED_MIME_TYPES`; the allow-list and the error message update automatically.
- `GET /upload/` exposes the live config (allowed/blocked extensions, MIME map, max size) without authentication, so config changes are immediately visible to any client.
