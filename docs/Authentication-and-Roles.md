# Authentication and Roles

Skilta Piikki has no passwords and no sessions. The app runs as a Telegram Mini App, and every API request carries the signed *init data* that Telegram gives the Mini App when it opens. The backend checks that signature with the bot token, finds the user by Telegram ID (or creates a pending one) and then applies one of two role checks: *member* (an approved, active user) or *admin*. This page covers that flow, the user states, how the first admins are created and what each role can do. Deactivating and deleting members is covered in [Members Lifecycle](Members-Lifecycle.md).

Key files:

| File | Role |
|---|---|
| [backend/app/auth/telegram.py](../backend/app/auth/telegram.py) | Init data validation, `get_current_user`, `require_active_user`, `require_admin`, the `DEV_MODE` user |
| [backend/app/models/user.py](../backend/app/models/user.py) | `User` model and the listener that stamps `approved_at` |
| [backend/app/seed.py](../backend/app/seed.py) | Admin bootstrap from `ADMIN_TELEGRAM_IDS` on every startup |
| [backend/app/routers/users.py](../backend/app/routers/users.py) | `/api/me`, approve/deny, promote/demote |
| [frontend/src/main.tsx](../frontend/src/main.tsx), [frontend/src/api/client.ts](../frontend/src/api/client.ts) | Reading `initData` and sending the header |
| [frontend/src/App.tsx](../frontend/src/App.tsx) | The pending-approval screen and the admin UI gate |

## Request flow

```mermaid
sequenceDiagram
    autonumber
    participant TG as Telegram client
    participant FE as Mini App (React)
    participant BE as FastAPI backend
    participant DB as PostgreSQL

    TG->>FE: Open Mini App with window.Telegram.WebApp.initData<br/>(query string signed by Telegram with the bot token)
    FE->>FE: main.tsx: setInitData(tg.initData)
    FE->>BE: GET /api/me<br/>Authorization: tma <initDataRaw>
    alt DEV_MODE=true
        BE->>DB: get or create "Dev User" (telegram_id 999999999, admin)
    else normal
        BE->>BE: validate_init_data(): HMAC-SHA256 check,<br/>auth_date no older than 1 h, parse user JSON
        BE-->>FE: 401 {"detail": "..."} if invalid
        BE->>DB: SELECT user WHERE telegram_id = tg_user.id
        alt unknown Telegram ID
            BE->>DB: INSERT pending user (is_active = false)
        else known
            BE->>DB: refresh first_name / last_name / username
        end
    end
    BE-->>FE: MeOut (is_active, is_admin, balance, ...)
    alt is_active = false
        FE->>FE: show "Access Pending" screen
    else active
        FE->>FE: render app, admin tabs if is_admin
        FE->>BE: later calls carry the same header.<br/>require_active_user / require_admin give 403 when the role is missing
    end
```

## Frontend: sending the header

[main.tsx](../frontend/src/main.tsx) reads `window.Telegram.WebApp.initData` once at startup, calls `tg.ready()` and `tg.expand()`, and passes the string to `setInitData()`. Every call through `apiRequest<T>()` in [client.ts](../frontend/src/api/client.ts) then sends:

```
Authorization: tma <initDataRaw>
```

The header is only added when init data exists. Opened outside Telegram, for example in a normal browser, the app sends no header and every call returns `401`, unless the backend runs with `DEV_MODE`. On a non-2xx response `apiRequest` throws `new Error(body.detail)`, so the backend's `detail` text is what the user sees.

The frontend's checks are for display only. `App.tsx` shows `PendingApprovalPage` when `/api/me` returns `is_active: false`, and the admin tabs and pages only render when `user.is_admin` is true. The backend enforces every permission on its own.

The init data is read only once. If the Mini App stays open for more than an hour, requests start failing with `401 "Init data expired"` (see below) until the user closes and reopens the app.

CSV downloads are the one exception to the header rule: Telegram's download sheet can't send headers. See [Export download links](#export-download-links).

## Backend: validating init data

`validate_init_data(init_data_raw, bot_token)` follows Telegram's [Mini App validation scheme](https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app):

1. Parse the query string with `parse_qs` and take out `hash`.
2. Build the *data-check-string*: every other `key=value` pair (URL-decoded), sorted alphabetically and joined with `\n`.
3. Derive `secret_key = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)`.
4. Compute `HMAC_SHA256(key=secret_key, msg=data_check_string)` as hex and compare it with `hash` in constant time (`hmac.compare_digest`).
5. **Expiry**: if `auth_date` is present and more than `INIT_DATA_EXPIRY_SECONDS = 3600` (1 hour) old, reject. The age check is skipped when `auth_date` is missing, and an `auth_date` in the future is not rejected.
6. Parse the `user` field as JSON and return it.

`get_current_user` turns any `ValueError` from this into a `401` whose `detail` is the error text:

| `detail` | Cause |
|---|---|
| `Missing or invalid Authorization header` | No header, or it doesn't start with `tma ` |
| `Missing hash` | Init data has no `hash` parameter |
| `Invalid hash` | Signature mismatch: data was tampered with, or it was signed by a different bot |
| `Init data expired` | `auth_date` is more than 1 hour old |
| `Missing user data` | No `user` field. This happens with init data from contexts that don't carry a user. |

> **`BOT_TOKEN` must be set in production.** Validation runs with whatever `BOT_TOKEN` holds. If it is empty and `DEV_MODE` is off, the HMAC key is derived from an empty string, and anyone can forge valid init data for any Telegram ID, admins included. There is no startup check for this. See [Configuration](Configuration.md).

### Resolving the user

After validation, `get_current_user` looks the user up by `telegram_id`:

- **Unknown ID**: a new `User` is created with `is_active = false`, using the Telegram `first_name` (or `"Unknown"`), `last_name` and `username`. This is self-registration, and the user is now a *pending registration*.
- **Known ID**: `first_name`, `last_name` and `username` are refreshed from Telegram and committed. This happens on **every authenticated request**, so `users.updated_at` moves with every call. A field that Telegram leaves out keeps its old value.

Deleted members have their `telegram_id` replaced with `-id` when they are anonymized. If that person opens the app again, they don't match the old row and register as a new pending user. See [Members Lifecycle](Members-Lifecycle.md).

## Dependencies (access levels)

Routers protect their endpoints with one of three FastAPI dependencies, each built on the one before:

| Dependency | Adds | Fails with |
|---|---|---|
| `get_current_user` | A valid header (or `DEV_MODE`). Returns the `User`, creating a pending one when needed. | `401` |
| `require_active_user` | `user.is_active` must be true | `403 "Your account is pending approval."` |
| `require_admin` | `require_active_user`, plus `user.is_admin` must be true | `403 "Admin access required"` |

Only `GET /api/me` uses plain `get_current_user`: pending and deactivated users need it to learn their own status, and it returns nothing about anyone else. Everything else needs at least `require_active_user`, so nobody sees other members, balances or products before an admin approves them. The export download (`GET /api/exports/{token}`) uses none of them. The [API Reference](API-Reference.md) lists the access level of every endpoint.

A deactivated admin keeps `is_admin = true` but fails `require_active_user`, so they lose admin access too.

## User states

The `users` table describes a user's state with four columns:

| State | `is_active` | `approved_at` | `deleted_at` | How you get there |
|---|---|---|---|---|
| **Pending registration** | false | null | null | First request from an unknown Telegram ID |
| **Member** | true | set | null | An admin approves the registration, an admin adds the user directly, or the admin bootstrap |
| **Admin** | true | set | null | A member with `is_admin = true` (promotion or `ADMIN_TELEGRAM_IDS`) |
| **Deactivated** | false | set | null | An admin deactivates the member (one at a time or "deactivate all") |
| **Deleted** | false | set | set | An admin deletes a deactivated member (anonymized) |

```mermaid
stateDiagram-v2
    [*] --> Pending: first request from unknown Telegram ID
    [*] --> Member: added by admin or ADMIN_TELEGRAM_IDS
    Pending --> Member: activate
    Pending --> [*]: deny (row removed)
    Member --> Deactivated: deactivate / deactivate-all
    Deactivated --> Member: activate
    Deactivated --> Deleted: delete (anonymize)
    Member --> Member: promote / demote (is_admin)
```

### `approved_at` and migration 014

`approved_at` (added in [014_user_approved_at.py](../backend/alembic/versions/014_user_approved_at.py)) separates a pending registration from a deactivated former member. Both have `is_active = false`, but they must be handled differently. A pending user can be *denied*, which hard-deletes the row. A former member owns transactions and debts, so they can only be deactivated or deleted (anonymized).

- `approved_at` is not set by the routers. A SQLAlchemy `before_insert`/`before_update` listener in [models/user.py](../backend/app/models/user.py) stamps it the first time a user is saved with `is_active` not false. That covers approval, users added by an admin (the model defaults `is_active` to true), seeded admins and the dev user. It is never cleared, so a deactivated member keeps theirs.
- The migration backfilled `approved_at = created_at` for users who were active at the time, or who had any transactions, fiscal debts, slot spins or reward grants.
- The admin users page sorts inactive users with the same rule: `!is_active && !approved_at` are pending, and `!is_active && approved_at` are deactivated.

## Self-registration and approval

1. A new person opens the Mini App. The first `GET /api/me` creates them as a pending user and returns `is_active: false`, so the frontend shows "Access Pending". They get no Telegram message at this point, and admins are not notified either. Admins see the registration in the Pending section of the users page.
2. An admin either:
   - **approves**: `PUT /api/users/{id}/activate`. This sets `is_active = true`, `approved_at` gets stamped, the action is audited as `user.activate`, and the user gets the `user_approved` message template. The same endpoint reactivates a deactivated member and sends the same message.
   - **denies**: `DELETE /api/users/{id}/deny`. This hard-deletes the row (audited as `user.deny`). It is refused with `409` once the user has ever been approved or has any history.
3. Admins can also skip self-registration: `POST /api/users` and `POST /api/users/bulk` create users who are active straight away, given their Telegram ID and name. When that person opens the app, their real name replaces what the admin typed.

There is no automatic approval and no invite link.

## Admin bootstrap (`ADMIN_TELEGRAM_IDS`)

`ADMIN_TELEGRAM_IDS` is a comma-separated list of Telegram user IDs ([config.py](../backend/app/config.py)). `seed()` in [seed.py](../backend/app/seed.py) runs on **every** backend startup, after migrations, and for each ID:

- If no user has that ID, it creates one with `first_name = "Admin"`, `is_admin = true` and `is_active = true`. The real name is filled in from Telegram on that person's first request.
- If the user exists but is not an admin, it sets `is_admin = true`.
- If the user is already an admin, it does nothing.

Things to know:

- Bootstrap **does not reactivate** anyone. If a listed person already exists as a pending or deactivated user, they become `is_admin = true` but stay inactive, so `require_admin` still turns them away. Activate them with another admin, or in the database.
- Because it runs on every startup, **demoting a listed admin only lasts until the next restart or deploy**. To remove someone for good, take them off the list as well.
- Bootstrap changes are not written to the audit log. They are only printed to stdout.

Use the list to get the first admin in. After that, admins should be managed in the app.

## Promote and demote

| Action | Endpoint | Rules | Side effects |
|---|---|---|---|
| Promote | `PUT /api/users/{id}/promote` | Any non-deleted user. It doesn't check that the target is active. | `is_admin = true`, audit `user.promote`, `user_promoted` message |
| Demote | `PUT /api/users/{id}/demote` | Not yourself (`400`). Not when only one active admin is left (`400 "Cannot demote the last admin"`). | `is_admin = false`, audit `user.demote`, `user_demoted` message |

Admins can't deactivate or deny themselves either, and a member has to be demoted before they can be deleted. All admins have the same powers: there is no super-admin or finer-grained permission.

## What members and admins can do

| Area | Member (active) | Admin (also everything a member can do) |
|---|---|---|
| Profile | See own balance, open fiscal debt total, history | See all users with balances and open debts |
| Drinks | Log purchases, then change, cancel or settle them inside the undo window. Pin favourites. | Create, edit and deactivate products and set cost prices |
| Payments | Request a payment (goes to pending) | Log payments for anyone, approve or reject pending transactions, undo or finish decisions |
| Fiscal | See the current period and own debts, request a debt payment | Close the period, see stats and debts, approve, reject or mark debts paid |
| Members | View the leaderboard | Add users, approve or deny registrations, activate or deactivate (also all at once), promote or demote, delete |
| Rewards | Receive them | Create, edit and deactivate rewards, grant one-time rewards, see grants and scheduler health |
| Slot machine | Spin, see own history and stats | Global stats, switch the game on or off |
| Messaging | Receive Telegram notifications | Edit message templates, send newsletters |
| Oversight | none | Purchase reports, CSV exports, ledger check, audit log |

A pending registration can only call `GET /api/me`. The UI shows them only the "Access Pending" screen. A deactivated member can call the same endpoint and sees the same screen, which says their account is waiting for approval.

## `DEV_MODE`

With `DEV_MODE=true` (set by [docker-compose.yml](../docker-compose.yml) for local development):

- `get_current_user` **ignores the `Authorization` header** and always returns the "Dev User" (`telegram_id = 999999999`, `first_name = "Dev"`, `last_name = "User"`, `username = "devuser"`, `is_admin = true`). The user is created on the first request, and since it is active it gets `approved_at` like anyone else.
- Every request is made as that one user, so you can't act as another member. To see the pending screen or the member view, demote or deactivate the Dev User in the database, or turn `DEV_MODE` off and use real init data.
- The Telegram bot client only logs messages instead of sending them ([telegram_bot.py](../backend/app/services/telegram_bot.py)).
- `python -m app.dev_seed` refuses to run without `DEV_MODE`. It adds sample members, one of them pending, so you can try the approval flow. See [Getting Started](Getting-Started.md).

**Never enable `DEV_MODE` in production.** Anyone who can reach the API would be an admin.

## Export download links

CSV exports use a second, narrow auth mechanism, because Telegram's in-app download (`WebApp.downloadFile`) can't attach headers. An admin calls `POST /api/admin/exports` with the normal header and gets back `/api/exports/<token>`. The token is a JSON payload (export kind, format, parameters, the admin's user id, expiry) signed with HMAC-SHA256. Its key is derived from `BOT_TOKEN`, or is a random key per process when no token is set. The link is valid for 5 minutes. On download, the backend checks the signature and expiry and that the admin is still an active admin. See [Reports and Exports](Reports-and-Exports.md).

## Related pages

- [API Reference](API-Reference.md): the access level of every endpoint
- [Members Lifecycle](Members-Lifecycle.md): deactivation, deactivation warnings, deletion and anonymization
- [Configuration](Configuration.md): `BOT_TOKEN`, `ADMIN_TELEGRAM_IDS`, `DEV_MODE`, `CORS_ORIGINS`
- [Audit Log](Audit-Log.md): what admin actions record
- [Messaging and Newsletters](Messaging-and-Newsletters.md): the `user_approved`, `user_promoted` and other templates
