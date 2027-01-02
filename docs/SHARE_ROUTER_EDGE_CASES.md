# Share Router — Edge Cases & Caveats

Reference for the share-link endpoints: request/response shapes, limits, auth rules, expiry, and the failure modes that are easy to miss. Intended for client implementors and contributors extending the share feature.

**Routes:** `POST /share/`, `GET /share/{token}`, `DELETE /share/{token}`
**Source:** [`backend/app/routers/share.py`](../backend/app/routers/share.py), [`backend/app/schemas.py`](../backend/app/schemas.py) (`ShareCreateRequest`, `ShareRecord`), [`backend/app/models.py`](../backend/app/models.py) (`SharedSnippet`)

---

## Endpoints at a glance

| Route | Auth | Success | Purpose |
|---|---|---|---|
| `POST /share/` | Bearer JWT required | `200` + `ShareRecord` | Create a share link for a code + analysis result |
| `GET /share/{token}` | **None — fully public** | `200` + `ShareRecord` | Load a share by its token |
| `DELETE /share/{token}` | Bearer JWT required, owner or admin | `204`, empty body | Delete a share |

- Creation returns **`200`, not `201`** — no `status_code` is set on the `POST` route.
- The token is returned in the **`id`** field. There is no `token` field in any response, and `result` is a parsed JSON object, never a raw JSON string.
- There is no list endpoint, no update endpoint, and no per-user cap on the number of shares in this router.

---

## Creating a share (`POST /share/`)

Request body (`ShareCreateRequest`):

```json
{
  "action": "analyze",
  "code": "def divide(a, b):\n    return a / b",
  "result": { "issues": [], "clean": true }
}
```

- **`code`** (required): 1 to `settings.max_code_chars` characters — **20,000 by default**, overridable with the `MAX_CODE_CHARS` environment variable (read once at process start; changing it requires a restart). Over the limit is a `422` validation error, not a `413`.
- **`result` or `result_json`** (one is required): send the analysis result either as a JSON object in `result`, or as a JSON string in `result_json`. Sending neither is a `422` (`result or result_json is required`). Details that are easy to miss:
  - If **both** are sent, `result` wins and `result_json` is ignored for storage — but `result_json` is still validated, so malformed JSON in `result_json` fails the whole request with `422` even when a valid `result` is present.
  - `result_json` must parse to a JSON **object**. A valid JSON array or scalar (e.g. `"[1, 2]"`, `"5"`) is rejected with `422`, because the parsed value must fit the `result: dict` field. The same applies to sending `result` itself as a non-object.
  - There is no schema on the contents of the `result` object, but the router caps its serialized size at **512,000 bytes** (UTF-8) and rejects non-finite numbers (`NaN`/`Infinity`) — both are `422`. It is stored via `json.dumps`.
- **`action`** (optional, default `"share"`): 3–50 characters. It is echoed in the `POST` response but **is not stored in the database** — `GET /share/{token}` always returns `"action": "share"` regardless of what was posted. Clients must not rely on reading the original action back.
- **Sanitization is silent and lossy**: `code` has null bytes and ANSI escape sequences stripped before storage; `action` additionally has other control characters stripped; `result_json` has null bytes/ANSI stripped before parsing. HTML escaping is deliberately not applied. The router then trims `action` and `code` and rejects either if nothing is left (`422`, `<field> must not be empty`) — so whitespace-only or null-bytes-only `code` is rejected, not stored empty. The stored/echoed values are the trimmed ones.
- **Unknown extra fields are ignored** (Pydantic default), not rejected.
- **Token generation**: tokens are `secrets.token_urlsafe(8)` — 11 URL-safe characters. On a collision with an existing token the router retries with a fresh candidate, up to 5 attempts total; if all five collide it returns `500` with detail `Could not create share token`. The database column is `String(64)` with a unique constraint, so tokens are unique but the retry loop, not the constraint, is what normally resolves collisions.

Success response (`ShareRecord`):

```json
{
  "id": "aB3xYz9kQ2w",
  "user_id": 42,
  "action": "analyze",
  "code": "def divide(a, b):\n    return a / b",
  "result": { "issues": [], "clean": true },
  "created_at": "2026-12-23T14:05:00+00:00"
}
```

The exact `created_at` format can vary with the database backend (whether the stored timestamp round-trips as timezone-aware), so clients should parse it as ISO 8601 rather than string-matching it.

---

## Authentication

`POST` and `DELETE` depend on `get_current_user` (Bearer JWT). `GET` has no auth dependency at all.

| Situation | Result |
|---|---|
| No `Authorization` header on `POST`/`DELETE` | `401`, `Authentication required` |
| Malformed, expired, or wrongly signed JWT | `401`, `Invalid token` |
| Revoked token (logged out / denylisted `jti`) | `401`, `Token has been revoked` |
| Token's user no longer exists | `401`, `User not found` |
| User is pending account deletion | `401`, `User is pending deletion` |
| `GET` with no header, or any header | `200` if the token exists and is unexpired — the header is ignored |

- **Anyone who has the link can read the share**, including after the owner logs out or the owner's access token expires. The share token is the only credential; treat links as public once shared.
- Access-token lifetime is `ACCESS_TOKEN_MINUTES` (default 720 minutes = 12 hours). It affects creating/deleting shares only, never reading them.

---

## Reading a share (`GET /share/{token}`) and expiry

- **Shares expire 7 days after creation.** Expiry is enforced lazily at read time: `created_at < now - 7 days` returns `404` with detail `Shared result expired`. The comparison is strict, so a share exactly 7 days old is still served; it starts failing immediately after.
- **Unknown vs expired tokens are distinguishable by the detail message**, even though both are `404`:
  - Never existed (or unparseable stored timestamp): `Shared result not found or expired`
  - Existed but older than 7 days: `Shared result expired`
  - Clients that need to tell "bad link" from "old link" can match on this text, but should not depend on it as a stable API contract.
- **Expired rows are not deleted by reading them.** The router only refuses to serve them; the row stays in the `shares` table until someone deletes it. There is no cleanup job in this router.
- Timestamps stored without timezone info are assumed to be UTC when the expiry check runs.
- **Token format is validated before lookup**: after trimming, a token must be 1–64 characters of `[A-Za-z0-9_-]`; anything else is `422` (`Invalid share token format`), not `404`. The same check runs on `DELETE`.
- **Corrupted stored payloads return `500`** (`Stored share payload is corrupted`) if `result_json` in the database no longer parses to a JSON object — distinct from the `404` expiry/not-found cases.
- **Database failures return `503`** (`A database error occurred while processing your request`) on create, read, and delete, instead of leaking a raw `500`.
- `GET` (and `POST`) call `Base.metadata.create_all()` on every request to make sure the tables exist; `DELETE` does not. This is a no-op once tables exist, but it means read/create requests touch schema metadata each time.

---

## Deleting a share (`DELETE /share/{token}`)

- Only the **owner** or an **admin** (`is_admin`) can delete. An authenticated non-owner gets `403` with detail `Not authorized to delete this share`; the share is left untouched.
- Unknown token: `404` with detail `Shared result not found` — note this message differs from the `GET` messages above.
- Success is `204` with an empty body. Deleting the same token again returns `404`.
- **Expiry does not block deletion**: an expired share can still be deleted by its owner or an admin, because the delete path performs no expiry check. This is the only way expired rows are removed through the API.
- Every successful deletion writes an audit-log entry (`action="delete_share"`, target `SharedSnippet`, details containing only `owner_id`). The share token is deliberately never written to the audit log.

---

## Limits and configuration summary

| Constraint | Value | Where it comes from |
|---|---|---|
| `code` length | 1–20,000 chars (default) | `MAX_CODE_CHARS` env → `settings.max_code_chars` |
| `action` length | 3–50 chars, default `"share"` | `ShareCreateRequest` field |
| `result` / `result_json` | One required; must be / parse to a JSON object; serialized result ≤ 512,000 bytes, no `NaN`/`Infinity` | `ShareCreateRequest` validators + router check |
| Share lifetime | 7 days from `created_at`, enforced on `GET` | `share.py` expiry check |
| Token | 11 URL-safe chars, unique, max 5 generation attempts; lookup accepts 1–64 chars of `[A-Za-z0-9_-]` | `secrets.token_urlsafe(8)` + router token check |
| Rate limiting | **Not applied to `/share/*`** | The rate-limit middleware in `main.py` only covers `/analyze/`, `/explanation/`, `/debugging/`, `/suggestions/` |

---

## Examples

Valid create (authenticated):

```http
POST /share/
Authorization: Bearer <access-token>
Content-Type: application/json

{ "code": "print('hello')", "result": { "ok": true } }
→ 200 { "id": "...", "user_id": 42, "action": "share", "code": "print('hello')", "result": { "ok": true }, "created_at": "..." }
```

Valid create using `result_json` instead:

```json
{ "code": "print('hello')", "result_json": "{\"ok\": true}" }
```

Invalid requests:

| Request | Result |
|---|---|
| `POST /share/` with no `Authorization` header | `401`, `Authentication required` |
| `{ "code": "x" }` (no `result`/`result_json`) | `422`, `result or result_json is required` |
| `{ "code": "x", "result_json": "not json" }` | `422`, `result_json must be valid JSON` |
| `{ "code": "x", "result_json": "[1, 2]" }` | `422` — parses, but is not a JSON object |
| `{ "code": "", "result": {} }` | `422` — `code` below minimum length 1 |
| `code` longer than 20,000 chars (default config) | `422` — over `max_code_chars` |
| `{ "action": "ab", "code": "x", "result": {} }` | `422` — `action` below minimum length 3 |
| `GET /share/doesnotexist` | `404`, `Shared result not found or expired` |
| `GET /share/bad.token!` | `422`, `Invalid share token format` |
| `{ "code": "   ", "result": {} }` | `422`, `code must not be empty` (trimmed before storage) |
| `GET` on a share created 8 days ago | `404`, `Shared result expired` |
| `DELETE` by a different non-admin user | `403`, `Not authorized to delete this share` |
| `DELETE` on an unknown token | `404`, `Shared result not found` |
