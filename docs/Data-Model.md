# Data Model

The backend stores everything in PostgreSQL through SQLAlchemy 2.0 declarative models in [backend/app/models/](../backend/app/models/), with the schema managed by Alembic migrations in [backend/alembic/versions/](../backend/alembic/versions/). This page lists every table, the values its status and type columns may hold, how the tables relate, which keys live in the `app_settings` key-value table, and what each migration changed. For how the money columns are used (balances, the ledger, fiscal debts) see [Money and Ledger](Money-and-Ledger.md).

## Conventions

- **Money** is `NUMERIC(10, 2)` in the database and `decimal.Decimal` in Python, never `float`. See [How money is stored](#how-money-is-stored).
- **Timestamps** are `DateTime` without a time zone and always hold **naive UTC**. Python writes `datetime.now(UTC)`. [database.py](../backend/app/database.py) pins every PostgreSQL session to `timezone=UTC`, because PostgreSQL would otherwise convert an aware value to the server's session time zone before dropping the offset. API responses mark them as UTC (`...Z`) through the `UtcDatetime` type in [schemas/common.py](../backend/app/schemas/common.py).
- **Constraint names** follow the naming convention in [database.py](../backend/app/database.py) (`pk_<table>`, `fk_<table>_<column>_<referred table>`, `ix_<table>_<column>`, `uq_<table>_<column>`, `ck_<table>_<name>`). Older migrations hard-code some names, so a migration that replaces a check constraint drops both the plain and the convention-expanded name (see migrations 006, 009 and 010).
- **Enums** are plain `String` columns guarded by `CHECK` constraints, not PostgreSQL enum types. Adding a value means a migration that drops and recreates the check.
- **Soft deletes**: rows that other rows point at are rarely deleted. Products, rewards and message templates have `is_active`; users have `is_active` (deactivated) and `deleted_at` (anonymized). The only hard deletes are a denied registration that never became a member, and a removed favourite.
- New models must be imported in [models/\_\_init\_\_.py](../backend/app/models/__init__.py) so Alembic and the app see them.

## ER diagram

```mermaid
erDiagram
    users ||--o{ transactions : "user_id"
    users ||--o{ transactions : "created_by_id / approved_by_id"
    products |o--o{ transactions : "product_id"
    users |o--o{ users : "added_by_id"
    fiscal_periods ||--o{ fiscal_debts : "fiscal_period_id"
    users ||--o{ fiscal_debts : "user_id"
    rewards ||--o{ reward_grants : "reward_id"
    users ||--o{ reward_grants : "user_id"
    transactions |o--o| reward_grants : "transaction_id"
    users ||--o{ slot_machine_spins : "user_id"
    transactions |o--o| slot_machine_spins : "transaction_id"
    users ||--o{ user_favourites : "user_id (cascade)"
    products ||--o{ user_favourites : "product_id (cascade)"
    users ||--o{ newsletters : "created_by_id"
    users |o--o{ audit_log : "actor_id (set null)"

    users {
        int id PK
        bigint telegram_id UK
        string first_name
        bool is_admin
        bool is_active
        numeric balance
        datetime approved_at
        datetime deleted_at
        int added_by_id FK
    }
    products {
        int id PK
        string name
        numeric price
        numeric cost_price
        string emoji
        bool is_active
        int sort_order
    }
    transactions {
        int id PK
        int user_id FK
        int product_id FK
        string type
        numeric amount
        string status
        int quantity
        numeric unit_cost
        datetime undo_until
        datetime decided_until
        bool notice_pending
        int approved_by_id FK
        int created_by_id FK
    }
    fiscal_periods {
        int id PK
        datetime started_at
        datetime ended_at
    }
    fiscal_debts {
        int id PK
        int fiscal_period_id FK
        int user_id FK
        numeric amount
        string status
        datetime paid_at
    }
    rewards {
        int id PK
        string name
        numeric amount
        string reward_type
        string recurrence_frequency
        datetime schedule_anchor
        datetime next_grant_date
        text assigned_user_ids
        bool is_active
        int created_by_id
    }
    reward_grants {
        int id PK
        int reward_id FK
        int user_id FK
        int transaction_id FK
        numeric amount
        datetime scheduled_for
        bool granted_by_scheduler
    }
    slot_machine_spins {
        int id PK
        int user_id FK
        numeric bet_amount
        numeric win_amount
        string symbols
        int transaction_id FK
    }
    user_favourites {
        int user_id PK
        int product_id PK
    }
    newsletters {
        int id PK
        int created_by_id FK
        string audience
        text markup
        text html
    }
    audit_log {
        int id PK
        int actor_id FK
        string actor_name
        string action
        string target_type
        int target_id
        text changes
    }
    message_templates {
        int id PK
        string event_type UK
        string template
        bool is_active
    }
    app_settings {
        string key PK
        string value
    }
```

`rewards.created_by_id` holds a user id but has **no** foreign key, so it is not drawn as a relationship.

## Tables

Every table has an integer `id` primary key (except `user_favourites` and `app_settings`) and a `created_at` timestamp unless noted.

### `users` — [user.py](../backend/app/models/user.py)

Members and admins. One row per Telegram account.

| Column | Type | Notes |
|---|---|---|
| `telegram_id` | `BIGINT`, unique, indexed | The Telegram user id used for authentication. A deleted member gets `-id` here, which frees the real id and can never collide with one. |
| `first_name`, `last_name`, `username` | `String` | Copied from Telegram. `first_name` is the display name everywhere. |
| `is_admin` | `Boolean` | Admin role. See [Authentication and Roles](Authentication-and-Roles.md). |
| `is_active` | `Boolean`, default `true` | `false` = pending registration or deactivated member. |
| `balance` | `NUMERIC(10,2)`, default `0.00` | Current tab. Negative means the member owes money. Must always equal the sum of the member's approved transactions; see [Money and Ledger](Money-and-Ledger.md#the-ledger). |
| `approved_at` | `DateTime`, nullable | When the member was **first** approved. `NULL` = a registration that was never approved; set = a member (active now or deactivated later). Filled automatically by a `before_insert` / `before_update` listener whenever `is_active` is not `false` and `approved_at` is empty, so every path that activates a user (approval, admin add, seeds) records it. |
| `deleted_at` | `DateTime`, nullable | Set when an admin deletes a member. The row stays, anonymized, so the member's transactions and debts still add up. Deleted users are hidden from lists. |
| `added_by_id` | FK `users.id`, nullable | The admin who added the user by hand. |
| `updated_at` | `DateTime` | Updated on every change. |

User states, derived from the columns (see [Members Lifecycle](Members-Lifecycle.md)):

| State | `is_active` | `approved_at` | `deleted_at` |
|---|---|---|---|
| Pending registration | `false` | `NULL` | `NULL` |
| Active member | `true` | set | `NULL` |
| Deactivated member | `false` | set | `NULL` |
| Deleted (anonymized) | `false` | set | set |

### `products` — [product.py](../backend/app/models/product.py)

The drinks (and anything else) members can put on their tab.

| Column | Type | Notes |
|---|---|---|
| `name` | `String` | |
| `price` | `NUMERIC(10,2)` | Sale price per unit. |
| `cost_price` | `NUMERIC(10,2)`, nullable | What one unit costs the guild. Optional, admin-only, never shown to members. Copied onto each purchase as `transactions.unit_cost`. |
| `emoji` | `String`, default `🍺` | |
| `is_active` | `Boolean` | Soft delete: inactive products cannot be bought but past purchases keep pointing at them. |
| `sort_order` | `Integer` | Display order in the product list. |

### `transactions` — [transaction.py](../backend/app/models/transaction.py)

The ledger. Every change to a balance is a row here; see [Money and Ledger](Money-and-Ledger.md).

| Column | Type | Notes |
|---|---|---|
| `user_id` | FK `users.id` | Whose balance the row affects. |
| `product_id` | FK `products.id`, nullable | Purchases only. |
| `type` | `String`, check `ck_transaction_type` | See below. |
| `amount` | `NUMERIC(10,2)` | **Signed** change to the balance: purchases negative, payments and rewards positive, games `win - bet`, adjustments either sign. |
| `status` | `String`, check `ck_transaction_status`, default `pending` | See below. Only `approved` rows count towards the balance. |
| `quantity` | `Integer`, default 1 | Purchases: number of units (1–99). Other types: 1. |
| `note` | `String`, nullable | Free text from the member or admin, or a generated label (reward name, slot symbols, adjustment reason). |
| `unit_cost` | `NUMERIC(10,2)`, nullable | Purchases only: the product's `cost_price` when bought, so a later cost change doesn't rewrite past profit. `NULL` = cost unknown. |
| `undo_until` | `DateTime`, nullable | Purchases only: until when the member may change or cancel it. |
| `decided_until` | `DateTime`, nullable | Set when an admin approves or rejects: until when the decision can be undone. |
| `notice_pending` | `Boolean`, default `false` | The user's Telegram message about the decision is still held back, waiting for the undo window to close. Partial index `ix_transactions_notice_due` on `decided_until WHERE notice_pending` (created in migration 011, not declared on the model). |
| `approved_by_id` | FK `users.id`, nullable | The admin who approved or rejected it (also set on admin adjustments). |
| `created_by_id` | FK `users.id`, nullable | Who created the row: the member for purchases and payment requests, the admin for logged payments and adjustments, `NULL` for scheduler-granted rewards and backfilled rows. |
| `updated_at` | `DateTime` | |

Transaction types:

| `type` | Created by | Sign of `amount` | Initial status |
|---|---|---|---|
| `purchase` | Member tapping a product | negative | `approved` with `AUTO_APPROVE_PURCHASES` (default), else `pending` |
| `payment` | Member's payment request, or an admin logging a cash payment | positive | `pending` |
| `reward` | Reward grant (manual or scheduler) | positive | `approved` |
| `game` | Slot machine spin | `win - bet` | `approved` |
| `adjustment` | Fiscal period close, member deletion, migration 009 backfill | either | `approved` |

Transaction statuses:

| `status` | Meaning | Counts toward balance |
|---|---|---|
| `pending` | Waiting for an admin | no |
| `approved` | In effect | **yes** |
| `rejected` | Refused by an admin | no |
| `cancelled` | A purchase the member undid inside its undo window (migration 010) | no |

### `fiscal_periods` — [fiscal_period.py](../backend/app/models/fiscal_period.py)

Accounting periods. The open period has `ended_at IS NULL`; closing one sets `ended_at` and immediately creates the next one with the same `started_at`. The seed ([seed.py](../backend/app/seed.py)) creates the first period. Nothing in the schema enforces "at most one open period"; the close endpoint relies on there being one.

| Column | Type | Notes |
|---|---|---|
| `started_at` | `DateTime` | |
| `ended_at` | `DateTime`, nullable | `NULL` for the current period. |

### `fiscal_debts` — [fiscal_debt.py](../backend/app/models/fiscal_debt.py)

A negative balance moved out of the tab when a period closed. One row per debtor per closed period.

| Column | Type | Notes |
|---|---|---|
| `fiscal_period_id` | FK `fiscal_periods.id` | The period that was closed. |
| `user_id` | FK `users.id` | |
| `amount` | `NUMERIC(10,2)` | **Positive**: how much is owed. |
| `status` | `String`, check `ck_fiscal_debt_status`, default `unpaid` | `unpaid`, `payment_pending` (member says they paid), `paid`, `written_off` (cancelled when the member was deleted, migration 015). |
| `paid_at` | `DateTime`, nullable | Set when marked paid. |

### `rewards` — [reward.py](../backend/app/models/reward.py)

Credit that admins hand out, once or on a schedule. See [Rewards](Rewards.md).

| Column | Type | Notes |
|---|---|---|
| `name`, `description` | `String`, `Text` | |
| `amount` | `NUMERIC(10,2)` | Credit per grant (the API requires `> 0`). |
| `reward_type` | `String`, check `ck_reward_type` | `one_time` or `recurring`. |
| `recurrence_frequency` | `String`, nullable, check `ck_recurrence_frequency` | `daily`, `weekly`, `monthly`, `yearly`; `NULL` for one-time rewards. |
| `schedule_anchor` | `DateTime`, nullable | Occurrence *n* is `schedule_anchor + n periods` (no drift, month-end safe; see [reward_schedule.py](../backend/app/services/reward_schedule.py)). |
| `next_grant_date` | `DateTime`, nullable, indexed (migration 002) | The next occurrence the scheduler will pay. |
| `assigned_user_ids` | `Text` | JSON array of user ids; `"[]"` means all users. |
| `is_active` | `Boolean` | Soft delete. |
| `created_by_id` | `Integer` | Admin user id, **without** a foreign key. |
| `updated_at` | `DateTime` | |

### `reward_grants` — [reward_grant.py](../backend/app/models/reward_grant.py)

One payout of a reward to one user. Name and amount are copied (denormalized) so history survives edits to the reward.

| Column | Type | Notes |
|---|---|---|
| `reward_id` | FK `rewards.id`, indexed | |
| `user_id` | FK `users.id`, indexed | |
| `transaction_id` | FK `transactions.id`, nullable | The `reward` transaction that credited the balance. |
| `reward_name`, `amount`, `note` | | Copies at grant time. |
| `granted_at` | `DateTime`, indexed | Used instead of `created_at`. |
| `granted_by_scheduler` | `Boolean` | |
| `scheduled_for` | `DateTime`, nullable | The schedule occurrence paid; `NULL` for manual grants. |

Unique constraint `uq_reward_grants_occurrence (reward_id, user_id, scheduled_for)`: a scheduled occurrence can be paid to a user only once. Manual grants have `scheduled_for = NULL`, and PostgreSQL treats NULLs as distinct, so they are not restricted.

### `slot_machine_spins` — [slot_machine_spin.py](../backend/app/models/slot_machine_spin.py)

Game history for the [Slot Machine](Slot-Machine.md).

| Column | Type | Notes |
|---|---|---|
| `user_id` | FK `users.id`, indexed | |
| `bet_amount`, `win_amount` | `NUMERIC(10,2)` | Both positive. The balance effect is the linked `game` transaction (`win - bet`). |
| `symbols` | `String` | JSON array of symbol names. |
| `transaction_id` | FK `transactions.id`, nullable | Linked since migration 009 (backfilled for older spins). |

### `user_favourites` — [user_favourite.py](../backend/app/models/user_favourite.py)

A product a member has starred. Composite primary key `(user_id, product_id)`; both foreign keys `ON DELETE CASCADE`. Removing a favourite deletes the row.

### `newsletters` — [newsletter.py](../backend/app/models/newsletter.py)

A broadcast sent through the bot. See [Messaging and Newsletters](Messaging-and-Newsletters.md).

| Column | Type | Notes |
|---|---|---|
| `created_by_id` | FK `users.id` | |
| `audience` | `String`, check `ck_newsletter_audience` | `everyone` or `admins`. |
| `markup` | `Text` | What the admin typed (formatting markers). |
| `html` | `Text` | The sanitized Telegram HTML that was sent. |
| `recipient_count`, `delivered_count`, `failed_count` | `Integer` | Delivery statistics. |
| `created_at` | `DateTime`, indexed | |

### `message_templates` — [message_template.py](../backend/app/models/message_template.py)

Text of the bot's event messages, editable by admins. `event_type` is unique; `is_active` switches a message off. Seeded event types (see [seed.py](../backend/app/seed.py)): `fiscal_period_closed`, `user_approved`, `payment_approved`, `payment_rejected`, `user_deactivated`, `user_promoted`, `user_demoted`, `debt_payment_approved`, `debt_payment_rejected`, `reward_granted`. Templates use `{user}`, `{amount}` and similar placeholders.

### `audit_log` — [audit_log.py](../backend/app/models/audit_log.py)

One row per admin action. See [Audit Log](Audit-Log.md).

| Column | Type | Notes |
|---|---|---|
| `actor_id` | FK `users.id`, `ON DELETE SET NULL`, indexed | |
| `actor_name` | `String` | Copied so the log stays readable; `"System"` when there is no actor. |
| `action` | `String`, indexed | Dotted name, e.g. `transaction.approve`, `fiscal_period.close`, `report.export`. |
| `target_type` | `String`, nullable | The target model's **table name** (`transactions`, `users`, `fiscal_debts`, ...). |
| `target_id` | `Integer`, nullable | No foreign key. |
| `target_label` | `String`, nullable | Human-readable label, e.g. `Payment 5.00 € · Alice`. |
| `changes` | `Text`, nullable | JSON `{"field": {"from": old, "to": new}}`. |
| `note` | `Text`, nullable | |
| `created_at` | `DateTime`, indexed | |

When a member is deleted, their name is scrubbed from the labels, `actor_name` and identity fields of past entries; the entries themselves stay.

### `app_settings` — [app_setting.py](../backend/app/models/app_setting.py)

A small key-value table (`key` primary key, `value` string, `updated_at`) for runtime state that doesn't deserve its own table. The keys in use:

| Key | Value | Written by | Read by |
|---|---|---|---|
| `slot_machine_enabled` | `"true"` / `"false"`. Seeded `"true"` by migration 004; a missing row also counts as enabled. | `PUT /api/slot-machine/admin/toggle` ([routers/slot_machine.py](../backend/app/routers/slot_machine.py)) | Slot machine status and spin endpoints |
| `ledger_check` | JSON `{"checked_at", "users_checked", "mismatches": [...]}` | `ledger.run_check()` (nightly job and `POST /api/admin/ledger-check`) ([services/ledger.py](../backend/app/services/ledger.py)) | `GET /api/admin/ledger-check` |
| `reward_scheduler_last_run` | JSON `{"finished_at", "due_rewards", "occurrences_granted", "failed_reward_ids"}` | Hourly reward job ([services/scheduler.py](../backend/app/services/scheduler.py)) | Scheduler status in the rewards admin view |

## How money is stored

[money.py](../backend/app/money.py) sets the rule: *money is stored as `NUMERIC(10, 2)` and handled as `Decimal`, never `float`.*

- **Database**: every money column is `NUMERIC(10, 2)`, i.e. up to 99 999 999.99 with exactly two decimals: `users.balance`, `transactions.amount`, `transactions.unit_cost`, `products.price`, `products.cost_price`, `rewards.amount`, `reward_grants.amount`, `fiscal_debts.amount`, `slot_machine_spins.bet_amount` and `win_amount`.
- **Python**: the models map them to `Decimal`. `to_cents()` rounds any value to whole cents with `ROUND_HALF_UP`. Floats are converted via `str()` first so `0.1` stays `0.10` instead of `0.1000000000000000055...`. `ZERO = Decimal("0.00")`.
- **API input** (`MoneyIn` in [schemas/common.py](../backend/app/schemas/common.py)): a `Decimal` with at most 10 digits and 2 decimal places. More decimals give a **422** instead of being silently rounded. Valid values are normalised to cents (`1.2` becomes `1.20`).
- **API output** (`Money`): rounded to cents and serialised as a plain JSON **number** (`-3.3`, not `"-3.30"`), so the frontend keeps working with numbers. The frontend must not do accounting arithmetic with these floats; it only displays them.
- **Balance updates** go through `adjust_balance()` ([services/balance.py](../backend/app/services/balance.py)), which issues `UPDATE users SET balance = balance + :delta` so concurrent requests can't overwrite each other.

Migration **007** moved every money column from `double precision` to `NUMERIC(10, 2)` using `round(column::numeric, 2)`. That also cleaned up float drift that had built up (e.g. `2.9999999999` became `3.00`). Before 007, balances were floats and small payments such as `0.1 + 0.2` didn't add up exactly; `test_small_payments_add_up_exactly` in [test_money.py](../backend/tests/test_money.py) guards against regressions. `cost_price` and `unit_cost` arrived later (013) and were `NUMERIC` from the start.

## Migrations

Migrations are numbered sequentially (`NNN_description.py`) and form a single linear chain. Run them with `alembic upgrade head` from `backend/`.

| # | Revision ID | What it changes |
|---|---|---|
| 001 | `001_initial_pg` | Initial PostgreSQL schema: `products`, `users`, `transactions` (types `purchase`/`payment`, statuses `pending`/`approved`/`rejected`), `fiscal_periods`, `fiscal_debts` (`unpaid`/`payment_pending`/`paid`), `message_templates`. Money columns are `Float`. |
| 002 | `002_add_rewards` | `rewards` and `reward_grants` tables, with indexes on grant user, reward and `granted_at` and on `rewards.next_grant_date`. |
| 003 | `003_add_slot_machine` | `slot_machine_spins` table with indexes on `user_id` and `created_at`. |
| 004 | `004_add_app_settings` | `app_settings` key-value table; seeds `slot_machine_enabled = 'true'`. |
| 005 | `005_add_newsletters` | `newsletters` table (audience check, `created_at` index). |
| 006 | `006_reward_schedule_ledger` | `rewards.schedule_anchor` (backfilled from `next_grant_date`); `reward_grants.scheduled_for`, `reward_grants.transaction_id` and the unique occurrence constraint; transaction type `reward`. Backfills an approved `reward` transaction for every existing grant. |
| 007 | `007_numeric_money` | Every money column from `Float` to `NUMERIC(10, 2)`, rounding existing values to the cent. |
| 008 | `008_add_audit_log` | `audit_log` table with indexes on `actor_id`, `action`, `created_at`. |
| 009 | `009_complete_ledger` | Makes the ledger complete: transaction types `game` and `adjustment`; `slot_machine_spins.transaction_id`. Backfills a `game` transaction per past spin, an `adjustment` per past fiscal debt (the reset at period close), and one "Opening balance" adjustment per user for whatever difference remained, so every balance reconciles from then on. |
| 010 | `010_purchase_undo` | `transactions.undo_until`; status `cancelled`. Downgrade turns `cancelled` into `rejected`. |
| 011 | `011_decision_undo` | `transactions.decided_until` and `notice_pending`, plus the partial index `ix_transactions_notice_due`. |
| 012 | `012_user_favourites` | `user_favourites` table. |
| 013 | `013_cost_price` | `products.cost_price` and `transactions.unit_cost`. Existing purchases keep `NULL` (cost unknown). |
| 014 | `014_user_approved_at` | `users.approved_at`, backfilled with `created_at` for users who are active or have any history (transactions, debts, spins, reward grants). |
| 015 | `015_member_deletion` | `users.deleted_at`; fiscal debt status `written_off`. Downgrade turns `written_off` back into `unpaid`. |

### Adding a migration

1. Change or add the model (and register a new one in `models/__init__.py`).
2. Create `backend/alembic/versions/NNN_short_name.py` with the next number. Set `down_revision` to the previous revision ID (the IDs don't always equal the file names; see the table above).
3. Write `upgrade()` and a working `downgrade()`. If you change the allowed values of a `CHECK` constraint, drop both possible names (`ck_<name>` and `ck_<table>_ck_<name>`) as migrations 006, 009 and 010 do.
4. Backfill data in the migration when the ledger rule (balance = sum of approved transactions) would otherwise break.
