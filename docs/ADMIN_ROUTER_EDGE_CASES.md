# Admin Router — Edge Case Reference

Edge cases of the privileged `/admin` API and the code that handles them.

**Routes:** `GET /admin/audit-logs`, `PUT /admin/users/{user_id}/role`, `DELETE /admin/users/{user_id}`
**Source:** [`admin.py`](../backend/app/routers/admin.py), [`security.py`](../backend/app/security.py), [`audit.py`](../backend/app/services/audit.py)

---

## Authentication and authorization

| Case | Result |
|---|---|
| No token, invalid token, or revoked token | `401` |
| Token belongs to a user that no longer exists | `401` |
| Caller's account is `pending_deletion` | `401`, even if the caller is an admin |
| Authenticated non-admin | `403` |

`is_admin` is read from the database on each request (`get_current_user`), so a role change applies to tokens already issued.

## `GET /admin/audit-logs`

- Entries are ordered by `id`, newest first.
- `action` is an exact match. An unknown action returns `200` with `[]`.
- `limit` must be 1 to 200 (default 50), `offset` at least 0, `actor_id` at least 1, and `action` 1 to 100 characters. Otherwise `422`.
- Pagination is offset-based, so entries written between two page requests shift later pages and can repeat a row.
- `details` that is not a JSON object (legacy rows) is returned as `{"message": <raw text>}` (`_parse_details`). Empty `details` is returned as `null`.

## `PUT /admin/users/{user_id}/role`

- An unknown `user_id` returns `404`; `user_id` below 1 returns `422`.
- Setting the role the user already has returns `200` and still writes an audit entry.
- **An admin can demote themselves**, including the last remaining admin. There is no guard.
- `is_admin` accepts values Pydantic can coerce to a boolean, such as `"yes"`.

## `DELETE /admin/users/{user_id}`

- Deleting your own account returns `400`.
- Deleting an unknown or already deleted user returns `404`.
- Share links are deleted explicitly (`delete_user_shares`). History and favorites are removed by the ORM cascade on `User`.
- Deletion is immediate. It does not use the 30-day retention flow and writes no `UserDataPurgeAudit` row.
- The audit entry stores the deleted user's email in `details`.

## Failures and transactions

- A `SQLAlchemyError` raised by the route's own reads or writes returns `503` with a generic message. Writes are rolled back.
- The role change or deletion and its audit entry are committed together.
- A database error during authentication happens before these handlers and returns `500`.
- A non-database error from `record_audit` (for example a `ValueError` for an unparseable client IP) returns `500`; nothing is committed.

## Known limitations

| Limitation | Detail |
|---|---|
| Very large integers | A `user_id` or `actor_id` beyond the 64-bit range (e.g. `99999999999999999999`) passes validation and returns `500` on SQLite instead of `404`/`422`. |
| Last admin | Nothing prevents removing the only admin through self-demotion. |

