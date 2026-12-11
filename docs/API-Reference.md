# API Reference

This page lists every HTTP endpoint of the FastAPI backend: 73 endpoints across 13 routers. For each one it gives the method, path, who can call it, what it takes and returns, and the errors worth knowing about. The code is the source of truth. The routers live in [backend/app/routers/](../backend/app/routers/) and the request/response models in [backend/app/schemas/](../backend/app/schemas/). If this page and the code disagree, the code is right and this page needs fixing.

## Conventions

### Base path and interactive docs

Every router is mounted with the prefix `/api` in [main.py](../backend/app/main.py). All paths below are written in full, `/api` included. In production nginx forwards `/api/` to the backend ([frontend/nginx.conf](../frontend/nginx.conf)). In local dev, Vite's dev server proxies `/api` to `http://localhost:8000`, or to `API_PROXY_TARGET` when that is set.

FastAPI also serves its own generated docs at the backend root, outside `/api`:

| Path | What |
|---|---|
| `/docs` | Swagger UI. Try endpoints interactively (with `DEV_MODE=true` no auth header is needed). |
| `/redoc` | ReDoc view of the same schema |
| `/openapi.json` | The raw OpenAPI schema |

These paths are not under `/api/`, so the production nginx doesn't proxy them. Use them on the backend directly, for example `http://localhost:8000/docs` with docker compose.

There is no API versioning, no rate limiting and no health-check endpoint.

### Authentication and access levels

Every endpoint except the export download needs this header:

```
Authorization: tma <initDataRaw>
```

`<initDataRaw>` is the raw `Telegram.WebApp.initData` query string. The backend checks its HMAC signature against `BOT_TOKEN` and rejects it after one hour. The full flow, including `DEV_MODE` and self-registration, is in [Authentication and Roles](Authentication-and-Roles.md).

The **Access** column in the tables below uses these levels:

| Access | Dependency | Who passes |
|---|---|---|
| **Any user** | `get_current_user` | Any valid Telegram user, **including pending registrations and deactivated members**. The first call from an unknown Telegram ID creates a pending user. Only `GET /api/me` uses it, and it returns the caller's own record. |
| **Member** | `require_active_user` | Users with `is_active = true`. Others get `403 "Your account is pending approval."` |
| **Admin** | `require_admin` | Active users with `is_admin = true`. Others get `403 "Admin access required"`. |
| **Signed link** | none | No header. The URL carries a short-lived HMAC-signed token. |

### Errors

Errors use FastAPI's default JSON format:

```json
{ "detail": "Human-readable message" }
```

Request validation errors (wrong types, missing fields, money with more than 2 decimals, and so on) return `422` with FastAPI's list format: `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}`.

| Status | Used for |
|---|---|
| `400` | A business rule was broken: not pending, amount not positive, bad date range, "Cannot demote yourself", and similar |
| `401` | Missing or malformed `Authorization` header, bad hash, expired init data, missing user data |
| `403` | Not active, not admin, someone else's debt, slot machine disabled |
| `404` | The resource doesn't exist, or an export link has expired |
| `409` | Conflict: duplicate `telegram_id`, undo window closed, deletion or denial blocked |
| `422` | Request validation failed |

The frontend's `apiRequest` ([client.ts](../frontend/src/api/client.ts)) throws `new Error(body.detail)`, so the `detail` string is what users see in toasts. Keep these strings user-friendly.

### Money

Money is `NUMERIC(10, 2)` in the database and `Decimal` in the backend, but a **plain JSON number** on the wire ([schemas/common.py](../backend/app/schemas/common.py), [money.py](../backend/app/money.py)):

- **Requests** (`MoneyIn`): at most 10 digits with at most 2 decimals. `1.234` is rejected with `422`; values are never rounded silently. Accepted values are normalised to cents (`1.2` becomes `1.20`).
- **Responses** (`Money`): rounded to the cent (half up) and serialised as a JSON number, for example `-3.5` or `12.0`. Display code has to format to 2 decimals itself.

A member's balance is negative when they owe money. Purchases have negative `amount`. Payments, rewards and winning spins have positive `amount`. See [Money and Ledger](Money-and-Ledger.md).

### Timestamps

The database stores naive UTC. Responses mark these values as UTC (`UtcDatetime`), so they serialise with an offset, for example `2026-12-11T09:30:00Z`. Datetime inputs (report `start`/`end`, reward `start_at`, export ranges) accept an offset. Naive values are treated as UTC.

### Pagination and list limits

Only the audit log uses real pagination, a cursor with `before_id` and `has_more`. Every other list either returns everything or is capped:

| Endpoint | Cap |
|---|---|
| `GET /api/transactions/mine` | latest 50 |
| `GET /api/slot-machine/history` | `?limit=` (default 50, no upper bound) |
| `GET /api/rewards/grants` | `?limit=` (default 100, no upper bound) |
| `GET /api/admin/newsletters` | latest 100 |
| `GET /api/admin/reports/purchases` | first 500 transactions (`transactions_truncated` tells you when there were more) |
| `GET /api/admin/audit-log` | `?limit=` 1 to 200 (default 50), cursor-paged |

### Audit and notifications

Most admin actions that change state also write an [audit log](Audit-Log.md) entry (`record(...)` in the routers). Several also send the affected user a Telegram message from an editable [message template](Messaging-and-Newsletters.md). The notes below say which do.

---

## Current user and members

Router: [users.py](../backend/app/routers/users.py) · Schemas: [schemas/user.py](../backend/app/schemas/user.py) · Domain: [Members Lifecycle](Members-Lifecycle.md), [Authentication and Roles](Authentication-and-Roles.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/me` | Any user | none | `MeOut` |
| GET | `/api/leaderboard` | Active member | none | `UserOut[]` |
| GET | `/api/users` | Admin | none | `AdminUserOut[]` |
| POST | `/api/users` | Admin | `UserCreate` | `UserOut` |
| POST | `/api/users/bulk` | Admin | `{ "users": UserCreate[] }` | `UserOut[]` (only the ones created) |
| PUT | `/api/users/deactivate-all` | Admin | none | `{ "deactivated": int }` |
| PUT | `/api/users/{user_id}/activate` | Admin | none | `UserOut` |
| PUT | `/api/users/{user_id}/deactivate` | Admin | none | `UserOut` |
| PUT | `/api/users/{user_id}/promote` | Admin | none | `UserOut` |
| PUT | `/api/users/{user_id}/demote` | Admin | none | `UserOut` |
| DELETE | `/api/users/{user_id}/deny` | Admin | none | `{ "message": str }` |
| GET | `/api/users/{user_id}/deletion-preview` | Admin | none | `DeletionPreviewOut` |
| DELETE | `/api/users/{user_id}` | Admin | none | `{ "message": str }` |

**Shapes**

- `UserCreate`: `telegram_id: int`, `first_name: str`, `last_name?: str`, `username?: str`
- `UserOut`: `id`, `telegram_id`, `first_name`, `last_name`, `username`, `is_admin`, `is_active`, `balance: Money`, `approved_at: datetime | null`, `created_at`
- `AdminUserOut`: `UserOut` plus `fiscal_debt_total: Money`, the sum of the user's `unpaid` and `payment_pending` fiscal debts
- `MeOut`: `UserOut` plus `fiscal_debt_total: Money` and `total_balance: Money`. `total_balance` currently equals `balance`.
- `DeletionPreviewOut`: `balance: Money`, `fiscal_debt_to_write_off: Money`, `blockers: str[]`

**Notes**

- `GET /api/me` works for pending and deactivated users. The frontend calls it first and shows the "Access Pending" screen when `is_active` is false.
- `GET /api/leaderboard` returns every active user, sorted by balance ascending (biggest debt first), as full `UserOut` objects (with `telegram_id` and `balance`). Pending and deactivated users get `403`.
- `GET /api/users` leaves out deleted (anonymized) members and sorts by first name. The UI tells pending registrations (`!is_active && approved_at == null`) apart from deactivated members (`!is_active && approved_at != null`).
- `POST /api/users` returns `409` if the `telegram_id` already exists. Users created by an admin are **active straight away**, and `approved_at` is stamped. `POST /api/users/bulk` silently skips `telegram_id`s that already exist.
- `activate` approves a pending registration or reactivates a deactivated member. Either way it sends the `user_approved` message.
- `deactivate` returns `400 "Cannot deactivate yourself"`. It sends `user_deactivated`. The balance is kept.
- `deactivate-all` deactivates every active non-admin. It sends **no** messages and doesn't touch balances.
- `promote` sends `user_promoted`. It doesn't check whether the target is active.
- `demote` returns `400` for yourself, and `400 "Cannot demote the last admin"` when only one active admin is left. It sends `user_demoted`.
- `deny` hard-deletes a pending registration. It returns `400` for an active user or yourself, and `409` if the user was ever approved (`approved_at` set) or has any transactions, debts, spins or reward grants.
- `DELETE /api/users/{id}` anonymizes a deactivated member and writes off what they owe. It returns `409` with the blockers joined by `; ` when the preview lists any. All `{user_id}` endpoints return `404` for deleted members. The full rules are in [Members Lifecycle](Members-Lifecycle.md).

---

## Products and favourites

Routers: [products.py](../backend/app/routers/products.py), [favourites.py](../backend/app/routers/favourites.py) · Schemas: [schemas/product.py](../backend/app/schemas/product.py) · Domain: [Data Model](Data-Model.md), [Reports and Exports](Reports-and-Exports.md) (cost prices and profit)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/products` | Active member | none | `ProductOut[]` (active only) |
| GET | `/api/products/all` | Admin | none | `AdminProductOut[]` (active and inactive) |
| POST | `/api/products` | Admin | `ProductCreate` | `AdminProductOut` |
| PUT | `/api/products/{product_id}` | Admin | `ProductUpdate` (partial) | `AdminProductOut` |
| DELETE | `/api/products/{product_id}` | Admin | none | `{ "ok": true }` |
| GET | `/api/favourites` | Member | none | `int[]`, the product ids sorted ascending |
| PUT | `/api/favourites/{product_id}` | Member | none | `int[]` |
| DELETE | `/api/favourites/{product_id}` | Member | none | `int[]` |

**Shapes**

- `ProductOut`: `id`, `name`, `price: Money`, `emoji`, `is_active`, `sort_order`
- `AdminProductOut`: `ProductOut` plus `cost_price: Money | null`. Members never see cost prices.
- `ProductCreate`: `name`, `price: MoneyIn`, `cost_price?: MoneyIn`, `emoji = "🍺"`, `sort_order = 0`
- `ProductUpdate`: any of `name`, `price`, `cost_price`, `emoji`, `is_active`, `sort_order`. Only the fields you send are changed, so `is_active: true` brings a product back.

**Notes**

- Products are sorted by `sort_order`, then `name`.
- `DELETE /api/products/{id}` is a soft delete (`is_active = false`). Past transactions keep their reference.
- Creating, updating and deactivating a product are audited (`product.*`).
- The favourite endpoints are idempotent and always return the full, updated list of ids. `PUT` returns `404` if the product doesn't exist at all. Inactive products can still be favourited.

---

## Transactions: purchases, payments and admin decisions

Router: [transactions.py](../backend/app/routers/transactions.py) · Schemas: [schemas/transaction.py](../backend/app/schemas/transaction.py) · Services: [purchases.py](../backend/app/services/purchases.py), [decisions.py](../backend/app/services/decisions.py) · Domain: [Money and Ledger](Money-and-Ledger.md)

### Member endpoints

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| POST | `/api/transactions/purchase` | Member | `{ product_id: int, quantity: int = 1 }` | `TransactionOut` |
| GET | `/api/transactions/undoable` | Member | none | `TransactionOut[]` |
| PUT | `/api/transactions/{tx_id}/quantity` | Member | `{ quantity: int }` | `TransactionOut` |
| POST | `/api/transactions/{tx_id}/cancel` | Member | none | `TransactionOut` |
| POST | `/api/transactions/{tx_id}/settle` | Member | none | `TransactionOut` |
| POST | `/api/transactions/payment-request` | Member | `{ amount: MoneyIn, note?: str }` | `TransactionOut` |
| GET | `/api/transactions/mine` | Member | `?include_games=false` | `TransactionOut[]` |

### Admin endpoints

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| POST | `/api/transactions/payment` | Admin | `{ user_id: int, amount: MoneyIn, note?: str }` | `TransactionOut` |
| GET | `/api/transactions/pending` | Admin | none | `TransactionOut[]` |
| PUT | `/api/transactions/{tx_id}/approve` | Admin | none | `TransactionOut` |
| PUT | `/api/transactions/{tx_id}/reject` | Admin | none | `TransactionOut` |
| GET | `/api/transactions/recently-decided` | Admin | none | `TransactionOut[]` |
| PUT | `/api/transactions/{tx_id}/finish-decision` | Admin | none | `TransactionOut` |
| PUT | `/api/transactions/{tx_id}/undo-decision` | Admin | none | `TransactionOut` |

**`TransactionOut`**

| Field | Type | Notes |
|---|---|---|
| `id`, `user_id` | int | |
| `product_id` | int \| null | Set for purchases only |
| `type` | str | `purchase`, `payment`, `reward`, `game` or `adjustment` |
| `amount` | Money | Signed: purchases are negative |
| `status` | str | `pending`, `approved`, `rejected` or `cancelled` |
| `quantity` | int | Purchases. 1 for everything else. |
| `note` | str \| null | |
| `created_at` | datetime | |
| `approved_by_id`, `approved_by_name` | | The admin who decided it |
| `created_by_id`, `created_by_name` | | The member themselves, or the admin who logged it |
| `product_name`, `product_emoji`, `user_name` | str \| null | Denormalised for display |
| `undo_remaining_ms` | int \| null | Purchases only: milliseconds left to change or cancel it |
| `decision_remaining_ms` | int \| null | Approved or rejected rows: milliseconds left to undo the decision |
| `undo_window_ms` | int \| null | `UNDO_WINDOW_SECONDS × 1000`. Present whenever one of the two fields above is. |

The undo times are sent as durations, not deadlines, so a phone with the wrong clock still counts down correctly.

**Notes: purchases and the undo window**

- `purchase` returns `404` for an unknown or inactive product. A `quantity` below 1 is raised to 1, and the total quantity must stay ≤ 99 (`400`).
- If the same member bought the **same product** within its undo window, the new quantity is added to that open purchase and the window restarts. No new row is created. The row is charged at once when `AUTO_APPROVE_PURCHASES=true` (the default); otherwise it is `pending`. See [Configuration](Configuration.md).
- `quantity`, `cancel` and `settle` only work on the caller's own purchase while it is open (`pending` or `approved`) and inside `UNDO_WINDOW_SECONDS` plus 5 s of grace. Otherwise they return `404 "Purchase not found"` or `409 "This purchase can no longer be changed"`. `cancel` sets the status to `cancelled` and reverses the charge. `settle` closes the window early.
- `undoable` returns the caller's purchases whose window is still open, newest first.
- `mine` returns the caller's latest 50 transactions without cancelled rows. Slot machine spins (`type = game`) are left out unless you pass `?include_games=true`.

**Notes: payments and decisions**

- `payment-request` (member) and `payment` (admin, for any `user_id`) both create a **pending** `payment` transaction. A payment logged by an admin also has to be approved before it counts. A zero or negative amount returns `400`. `payment` returns `404` for an unknown user. It does not exclude deleted members.
- `pending` lists every pending transaction from all users, newest first.
- `approve` and `reject` return `400 "Transaction is not pending"` when there is nothing to decide. Approving applies `amount` to the balance immediately. The decision is audited, and it can be undone for `UNDO_WINDOW_SECONDS`. For payments, the member's Telegram message (`payment_approved` / `payment_rejected`) is held back until the window closes. A [scheduled job](Scheduled-Jobs.md) sends it then.
- `recently-decided` lists the decisions that can still be undone.
- `undo-decision` puts the transaction back to `pending` and reverses any balance change. Outside the window it returns `409`.
- `finish-decision` closes the window now and sends the held message straight away. If the decision is already final it returns `409`.

---

## Fiscal periods and debts

Router: [fiscal.py](../backend/app/routers/fiscal.py) · Schemas: [schemas/fiscal.py](../backend/app/schemas/fiscal.py) · Domain: [Money and Ledger](Money-and-Ledger.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/fiscal-periods` | Admin | none | `FiscalPeriodOut[]` (newest first) |
| GET | `/api/fiscal-periods/current` | Member | none | `FiscalPeriodOut` |
| POST | `/api/fiscal-periods/close` | Admin | none | `CloseResult` |
| GET | `/api/fiscal-periods/{period_id}/stats` | Admin | none | `FiscalPeriodStats` |
| GET | `/api/fiscal-periods/{period_id}/debts` | Admin | none | `FiscalDebtOut[]` (largest first) |
| GET | `/api/fiscal-debts/pending` | Admin | none | `FiscalDebtOut[]` with status `payment_pending` |
| GET | `/api/my/debts` | Member | none | `FiscalDebtOut[]` (the caller's `unpaid` and `payment_pending` debts) |
| POST | `/api/fiscal-debts/{debt_id}/request-payment` | Member | none | `FiscalDebtOut` |
| PUT | `/api/fiscal-debts/{debt_id}/approve` | Admin | none | `FiscalDebtOut` |
| PUT | `/api/fiscal-debts/{debt_id}/reject` | Admin | none | `FiscalDebtOut` |
| PUT | `/api/fiscal-debts/{debt_id}/mark-paid` | Admin | none | `FiscalDebtOut` |

**Shapes**

- `FiscalPeriodOut`: `id`, `started_at`, `ended_at | null` (null means the period is open), `created_at`
- `CloseResult`: `closed_period_id`, `debts_created`, `new_period_id`
- `FiscalDebtOut`: `id`, `fiscal_period_id`, `user_id`, `user_name`, `amount: Money` (positive), `status` (`unpaid`, `payment_pending`, `paid` or `written_off`), `paid_at`, `created_at`, `period_started_at`, `period_ended_at`
- `FiscalPeriodStats`: `id`, `started_at`, `ended_at`, `total_purchases`, `total_purchase_amount`, `purchase_cost`, `purchase_profit`, `margin_pct`, `cost_missing_items`, `total_payments`, `total_payment_amount`, `total_debt`, `debt_collected`, `debt_written_off`, `debt_outstanding`. All amounts are `Money`. The profit fields are null when no purchase had a cost price.

**Notes**

- `current` returns `404` when no period is open. That should only happen on a broken database, because the seed creates one.
- `close` ends the open period and starts a new one in one step. Every user with a negative balance, deactivated members included, gets an `unpaid` debt for that amount, and their balance is reset to 0 with an `adjustment` transaction. Positive balances carry over. Only active debtors get the `fiscal_period_closed` message. The close is audited. With no open period it returns `400`.
- The debt payment flow: `request-payment` moves `unpaid` to `payment_pending` (`403` if it isn't your debt, `400` if it isn't `unpaid`). `approve` moves `payment_pending` to `paid`. `reject` moves `payment_pending` back to `unpaid`. `approve` and `reject` return `400` unless the debt is `payment_pending`.
- `mark-paid` skips the request step and works from `unpaid` or `payment_pending`. It returns `400` if the debt is already `paid` or `written_off`.
- `approve` and `mark-paid` send `debt_payment_approved`. `reject` sends `debt_payment_rejected`. All three are audited.
- `{period_id}/debts` returns an empty list for an unknown period, not `404`.

---

## Reports and CSV exports

Routers: [reports.py](../backend/app/routers/reports.py), [exports.py](../backend/app/routers/exports.py) · Schemas: [schemas/report.py](../backend/app/schemas/report.py) · Service: [exports.py](../backend/app/services/exports.py) · Domain: [Reports and Exports](Reports-and-Exports.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/admin/reports/purchases` | Admin | `?start=…&end=…&status=approved&status=pending` | `PurchaseReport` |
| POST | `/api/admin/exports` | Admin | `ExportRequest` | `{ url: str, file_name: str }` |
| GET | `/api/exports/{token}` | Signed link | none | `text/csv` attachment |

**Purchase report**

- `start` and `end` are ISO datetimes. The window is `[start, end)` and counts purchases only. `start >= end` returns `400`.
- `status` can repeat. Allowed values are `pending`, `approved` and `rejected`; the default is `approved` + `pending`. Cancelled purchases are never included.
- `PurchaseReport` contains `start`, `end`, `statuses`, `total_items`, `total_amount`, `total_cost`, `total_profit`, `margin_pct`, `cost_missing_items`, `user_count`, `by_product: ProductSummary[]`, `by_user: UserSummary[]`, `transaction_count`, `transactions_truncated` and `transactions: TransactionOut[]` (at most 500).
  - `ProductSummary`: `product_id`, `product_name`, `emoji`, `items`, `amount`, `cost`, `profit`, `margin_pct`, `cost_missing_items`
  - `UserSummary`: `user_id`, `user_name`, `items`, `amount`, `products: ProductSummary[]`

**Exports**

`ExportRequest`:

| Field | Type | Notes |
|---|---|---|
| `kind` | `report_summary` \| `report_transactions` \| `fiscal_periods` \| `fiscal_debts` | Required |
| `format` | `excel_fi` \| `standard` | Default `excel_fi`: semicolons, decimal commas, `d.m.yyyy`, a BOM and CRLF line ends. `standard` uses commas, decimal points and ISO dates. |
| `start`, `end` | datetime | Required for the two `report_*` kinds (`400` if missing or out of order) |
| `statuses` | list | Same as the report's `status`. Default `["approved", "pending"]`. |
| `period_id` | int | Required for `fiscal_debts` (`404` if the period doesn't exist) |

- Downloads are two steps because Telegram's in-app download can't send the `Authorization` header. `POST /api/admin/exports` audits the export (`report.export`) and returns a relative URL `/api/exports/<token>`. The token is an HMAC-SHA256-signed payload (kind, format, params, admin id) that expires after **5 minutes**. Its key is derived from `BOT_TOKEN`; without one, a random key per process is used.
- `GET /api/exports/{token}` needs no header. An invalid or expired token returns `404 "This download link has expired"`. If the admin who asked for the link is no longer an active admin, it returns `403`. The file is built when you download it, not when the link is made, and is served with `Content-Disposition: attachment` and `Cache-Control: no-store`. A link can be used any number of times until it expires. Times in the CSV are in Helsinki time.

---

## Ledger check

Router: [ledger.py](../backend/app/routers/ledger.py) · Schemas: [schemas/ledger.py](../backend/app/schemas/ledger.py) · Domain: [Money and Ledger](Money-and-Ledger.md), [Scheduled Jobs](Scheduled-Jobs.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/admin/ledger-check` | Admin | none | `LedgerCheckOut` |
| POST | `/api/admin/ledger-check` | Admin | none | `LedgerCheckOut` |

- `LedgerCheckOut`: `checked_at: datetime | null`, `users_checked: int`, `mismatches: LedgerMismatch[]`. Each `LedgerMismatch` has `user_id`, `user_name`, `balance`, `ledger_total` and `difference`.
- `GET` returns the stored result of the last check. That check runs nightly. If no check has run yet, `checked_at` is null.
- `POST` runs the check now (it compares each balance with the sum of that user's approved transactions), stores the result in `app_settings` and returns it.

---

## Rewards

Router: [rewards.py](../backend/app/routers/rewards.py) · Schemas: [schemas/reward.py](../backend/app/schemas/reward.py) · Domain: [Rewards](Rewards.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/rewards` | Admin | none | `RewardOut[]` (newest first, inactive included) |
| GET | `/api/rewards/{reward_id}` | Admin | none | `RewardOut` |
| POST | `/api/rewards` | Admin | `RewardCreate` | `RewardOut` |
| PUT | `/api/rewards/{reward_id}` | Admin | `RewardUpdate` (partial) | `RewardOut` |
| DELETE | `/api/rewards/{reward_id}` | Admin | none | `RewardOut` (now inactive) |
| POST | `/api/rewards/grant` | Admin | `GrantRewardRequest` | `RewardGrantOut[]` |
| GET | `/api/rewards/grants` | Admin | `?limit=100` | `RewardGrantOut[]` (newest first) |
| GET | `/api/rewards/grants/user/{user_id}` | Admin | none | `RewardGrantOut[]` |
| GET | `/api/rewards/scheduler-status` | Admin | none | `SchedulerStatusOut` |

**Shapes**

- `RewardCreate`: `name` (1 to 100 characters), `description?`, `amount: MoneyIn` (> 0), `reward_type` (`one_time` or `recurring`), `recurrence_frequency?` (`daily`, `weekly`, `monthly` or `yearly`), `assigned_user_ids: int[]` (an empty list means all active members), `start_at?: datetime` (recurring only)
- `RewardUpdate`: any of `name`, `description`, `amount`, `recurrence_frequency`, `assigned_user_ids`, `is_active`
- `RewardOut`: the create fields without `start_at`, plus `id`, `is_active`, `next_grant_date`, `created_by_id`, `created_at`, `updated_at`
- `GrantRewardRequest`: `reward_id`, `user_ids: int[]` (at least 1), `note?`
- `RewardGrantOut`: `id`, `reward_id`, `user_id`, `user_name`, `reward_name`, `amount`, `note`, `granted_at`, `scheduled_for`, `granted_by_scheduler`
- `SchedulerStatusOut`: `state` (`ok`, `failing`, `stale` or `never`), `last_run_at`, `next_run_at`, `due_rewards`, `occurrences_granted`, `failed_reward_ids`

**Notes**

- `POST /api/rewards` returns `400` when the type and frequency don't match: recurring without a frequency, one-time with a frequency, or `start_at` on a one-time reward. It also returns `400` when `start_at` is more than 5 minutes in the past, or when any assigned user id doesn't exist. Without `start_at`, a recurring reward first pays out one period from now. With `start_at`, it first pays out at `start_at`.
- `PUT` restarts the schedule from now when the frequency changes. Reactivating a recurring reward continues its existing schedule from the next future occurrence, so periods that passed while it was inactive are not paid out. Setting `recurrence_frequency` on a one-time reward returns `400`.
- `DELETE` is a soft delete (`is_active = false`).
- `grant` only works for active **one-time** rewards (`404` if the reward is inactive or missing, `400` if it is recurring). Every listed user must be active (`400`). Each grant credits the balance through a `reward` transaction and sends the `reward_granted` message. Recurring rewards are paid by the hourly [scheduler](Scheduled-Jobs.md), not through this endpoint.
- `scheduler-status` reports `stale` when the hourly job hasn't finished a run for over 2 hours, and `failing` when its last run had rewards that errored.
- The `/rewards/grant`, `/rewards/grants` and `/rewards/scheduler-status` routes are declared before `/rewards/{reward_id}` on purpose, so that a word like `grants` is not parsed as a reward id. Keep that order when adding routes.
- `/rewards/grants/user/{user_id}` returns an empty list for an unknown user.

---

## Slot machine

Router: [slot_machine.py](../backend/app/routers/slot_machine.py) · Schemas: [schemas/slot_machine.py](../backend/app/schemas/slot_machine.py) · Domain: [Slot Machine](Slot-Machine.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/slot-machine/status` | Member | none | `{ enabled: bool }` |
| POST | `/api/slot-machine/spin` | Member | `{}` (an empty JSON object, which is required) | `SlotMachineSpinResponse` |
| GET | `/api/slot-machine/history` | Member | `?limit=50` | `SlotMachineHistory[]` |
| GET | `/api/slot-machine/stats` | Member | none | `SlotMachineStats` |
| GET | `/api/slot-machine/admin/stats` | Admin | `?scope=fiscal_period` | `SlotMachineAdminStats` |
| PUT | `/api/slot-machine/admin/toggle` | Admin | `{ enabled: bool }` | `{ enabled: bool }` |

**Shapes**

- `SlotMachineSpinResponse`: `symbols: str[]`, `win_amount`, `bet_amount`, `new_balance`
- `SlotMachineHistory`: `id`, `user_id`, `bet_amount`, `win_amount`, `symbols: str[]`, `created_at`
- `SlotMachineStats`: `total_spins`, `total_bet`, `total_won`, `net_result`, `biggest_win`, `theoretical_rtp: float`
- `SlotMachineAdminStats`: `total_spins`, `total_bet`, `total_won`, `house_profit`, `actual_rtp`, `theoretical_rtp`, `top_winners: SlotMachineTopWinner[]`, `period_start`, `period_end` (always null), `enabled`. Each `SlotMachineTopWinner` has `user_id`, `user_name`, `total_spins`, `total_bet`, `total_won` and `net_result`.

**Notes**

- The bet is always 1.00 €. One spin creates an approved `game` transaction for `win − bet` and a `slot_machine_spins` row in the same commit.
- `spin` returns `403 "Slot machine is currently disabled."` when the game is turned off. It returns `400` with a "blacklist limit" message when the balance is below −49 €, so a spin can never take a balance below −50 €.
- The on/off switch is the `slot_machine_enabled` row in `app_settings`. A missing row means enabled. Toggling is audited.
- `admin/stats` with `scope=fiscal_period` (the default) counts spins since the open period started. Any other value, such as `all_time`, counts everything. `top_winners` lists everyone who has spun, sorted by net result.

---

## Message templates and newsletters

Routers: [messages.py](../backend/app/routers/messages.py), [newsletters.py](../backend/app/routers/newsletters.py) · Schemas: [schemas/message.py](../backend/app/schemas/message.py), [schemas/newsletter.py](../backend/app/schemas/newsletter.py) · Domain: [Messaging and Newsletters](Messaging-and-Newsletters.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/message-templates` | Admin | none | `MessageTemplateOut[]` (sorted by `event_type`) |
| PUT | `/api/message-templates/{template_id}` | Admin | `{ template?: str, is_active?: bool }` | `MessageTemplateOut` |
| GET | `/api/admin/newsletters/audiences` | Admin | none | `{ everyone: int, admins: int }` |
| GET | `/api/admin/newsletters` | Admin | none | `NewsletterOut[]` (latest 100) |
| POST | `/api/admin/newsletters` | Admin | `NewsletterCreate` | `NewsletterOut` |

**Shapes**

- `MessageTemplateOut`: `id`, `event_type`, `template`, `is_active`, `variables` (the placeholders this event may use), `problem` (why the stored template can't be sent, or `null`). Templates are seeded once and can't be created or deleted through the API, only edited or switched off.
- `NewsletterCreate`: `audience` (`everyone` or `admins`), `markup` (the editor source, at most 20,000 characters), `html` (at most 50,000 characters)
- `NewsletterOut`: `id`, `audience`, `markup`, `html` (sanitized), `recipient_count`, `delivered_count`, `failed_count`, `created_by_id`, `created_by_name`, `created_at`

**Notes**

- Placeholders such as `{user}`, `{amount}` and `{reward_name}` in templates are filled in by the event that sends the message. `PUT /api/message-templates/{id}` returns `400` for a template with unmatched braces or a placeholder its event doesn't provide. Template updates are audited.
- The audience counts only include active users. `admins` means active admins.
- `POST /api/admin/newsletters` sanitizes the HTML down to what Telegram supports. It returns `400` if the result is empty or longer than Telegram's 4096 visible characters. The messages are sent **synchronously within the request**, with a 50 ms pause between recipients, so with a big audience the request takes a while. The newsletter is stored with its delivery counts and audited.

---

## Audit log

Router: [audit.py](../backend/app/routers/audit.py) · Schemas: [schemas/audit.py](../backend/app/schemas/audit.py) · Domain: [Audit Log](Audit-Log.md)

| Method | Path | Access | Body / query | Response |
|---|---|---|---|---|
| GET | `/api/admin/audit-log` | Admin | `?actor_id=&action=&before_id=&limit=50` | `AuditLogPage` |
| GET | `/api/admin/audit-log/filters` | Admin | none | `AuditFilters` |

- `AuditLogPage` is `{ entries: AuditEntryOut[], has_more: bool }`, newest first (by id). To get the next page, pass the last entry's `id` as `before_id`. `limit` must be between 1 and 200.
- `action` is either an exact action (`user.promote`) or a category without a dot (`user`), which matches every `user.*` action.
- `AuditEntryOut`: `id`, `actor_id` (null for system actions), `actor_name`, `action`, `target_type`, `target_id`, `target_label`, `changes` (`{field: {from, to}}` or null), `note`, `created_at`
- `AuditFilters`: `actors: {id, name}[]` and `actions: str[]`, the values that appear in the log, for the filter menus.

---

## Adding an endpoint

1. Add the route to the right router in [backend/app/routers/](../backend/app/routers/), or create a router and register it in [main.py](../backend/app/main.py) with `prefix="/api"`.
2. Protect it with `Depends(require_active_user)` or `Depends(require_admin)`. Use `get_current_user` only when pending or deactivated users really need it.
3. Use `MoneyIn` for amounts in requests, `Money` for amounts in responses and `UtcDatetime` for timestamps in responses ([schemas/common.py](../backend/app/schemas/common.py)).
4. Record an audit entry for admin actions that change state (see [Audit Log](Audit-Log.md)).
5. Add a typed client function in [frontend/src/api/](../frontend/src/api/) using `apiRequest<T>()`, and update this page.
