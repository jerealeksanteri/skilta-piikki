# Money and Ledger

This page covers the accounting core of Skilta Piikki: how a member's balance is kept, how purchases, payments, rewards and games change it, how admins approve and undo decisions, how the ledger proves every balance adds up, how fiscal periods turn negative balances into debts, and how cost price and profit are calculated. The tables behind all of this are described in [Data Model](Data-Model.md); the admin purchase reports and CSV files are in [Reports and Exports](Reports-and-Exports.md).

## The one rule

> **A user's balance always equals the sum of their approved transactions.**

`users.balance` is a cached running total. The `transactions` table is the ledger that explains it: every balance change, whatever caused it, is an `approved` row there. Two pieces of code enforce this:

- [services/balance.py](../backend/app/services/balance.py): `adjust_balance(db, user, delta)` is the **only** way the balance changes. It runs `UPDATE users SET balance = balance + :delta` rather than writing back a value computed in Python, so two requests changing the same balance at once can't overwrite each other. The row stays locked until the transaction commits, and `user.balance` is expired so it reloads on next access.
- [services/ledger.py](../backend/app/services/ledger.py): `run_check()` verifies the rule for every user (see [The ledger](#the-ledger)).

Every flow that calls `adjust_balance()` also creates or updates the matching transaction in the same database transaction. If you add a new way to change balances, do both, or use `record_adjustment()`.

### Sign convention

| Value | Meaning |
|---|---|
| `users.balance > 0` | The member has credit (paid in advance, rewards, winnings). |
| `users.balance < 0` | The member owes money. |
| `transactions.amount` | Signed delta applied to the balance: purchases negative, payments and rewards positive, games `win - bet`, adjustments either way. |
| `fiscal_debts.amount` | Positive: how much is owed from a closed period. |

All amounts are `Decimal` rounded to cents; see [How money is stored](Data-Model.md#how-money-is-stored).

### What the member sees

`GET /api/me` ([routers/users.py](../backend/app/routers/users.py)) returns `balance` and `fiscal_debt_total`, the sum of the member's debts that are `unpaid` or `payment_pending`. Debts are kept **separate** from the balance: once a period closes, the balance starts again from zero (or from the member's credit) and the old debt is shown on its own. The field `total_balance` currently just repeats `balance`.

The leaderboard (`GET /api/leaderboard`) lists active users by balance, lowest first.

## Transaction lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: payment, or purchase without auto-approve
    [*] --> approved: purchase with auto-approve, reward, game, adjustment
    pending --> approved: admin approves
    pending --> rejected: admin rejects
    approved --> pending: admin undoes the decision
    rejected --> pending: admin undoes the decision
    pending --> cancelled: member cancels the purchase
    approved --> cancelled: member cancels the purchase
    approved --> [*]
    rejected --> [*]
    cancelled --> [*]
```

Only `approved` changes the balance. Every arrow into or out of `approved` calls `adjust_balance()` with `+amount` or `-amount`. `rejected` and `cancelled` rows stay in the table for history but don't count in the balance, the ledger check or the fiscal statistics. Cancelled purchases are also left out of every report and the member's own history; rejected ones appear in the purchase report only when an admin asks for them with the status filter.

There are two independent undo windows, both `UNDO_WINDOW_SECONDS` long (default 60, see [Configuration](Configuration.md)):

| Window | Column | Who | What it allows |
|---|---|---|---|
| Purchase undo | `undo_until` | The member who bought | Change quantity, cancel, settle (close early) |
| Decision undo | `decided_until` | Any admin | Undo an approve/reject, or finish it early |

Both windows are checked on the **server's** clock, with a 5-second `GRACE` for slow networks. The API sends the time left as a duration (`undo_remaining_ms`, `decision_remaining_ms`, `undo_window_ms`) rather than a deadline, so a phone with a wrong clock still counts down correctly.

## Purchases

Code: [services/purchases.py](../backend/app/services/purchases.py), endpoints in [routers/transactions.py](../backend/app/routers/transactions.py). Tests: [test_purchase_undo.py](../backend/tests/test_purchase_undo.py).

### Buying

`POST /api/transactions/purchase` with `{product_id, quantity}` (active products only; quantity below 1 is treated as 1). `PurchaseService.create()`:

1. Locks the member's `users` row (`SELECT ... FOR UPDATE`), so two quick taps are handled one after the other.
2. Looks for an **open purchase of the same product** by this member: type `purchase`, status `pending` or `approved`, and `undo_until` still in the future. If there is one, the new quantity is **added to it** and its undo window restarts. Tapping the same drink three times in a row gives one row with quantity 3, not three rows.
3. Otherwise creates a new transaction:
   - `amount = -(product.price × quantity)`
   - `status = "approved"` if `AUTO_APPROVE_PURCHASES` (default `true`), else `"pending"`
   - `undo_until = now + UNDO_WINDOW_SECONDS`
   - `unit_cost = product.cost_price` (may be `NULL`), see [Cost price and profit](#cost-price-and-profit)
4. With auto-approve, charges the balance at once.

A purchase is recorded and charged straight away (rather than after the window) so it survives the member closing the app mid-countdown.

Quantity must stay between 1 and 99 (`MAX_QUANTITY`), including after merging; otherwise the request gets a 400.

### Changing, cancelling, settling

All three go through `PurchaseService.open_for_change()`, which locks the row and refuses with **409** if the purchase is not the member's, is not `pending`/`approved`, or is more than `GRACE` past `undo_until`.

| Endpoint | Effect |
|---|---|
| `PUT /api/transactions/{id}/quantity` | Sets a new quantity. The unit price is recomputed from the stored row (`-amount / quantity`), **not** from the product, so a price change meanwhile doesn't leak in. If approved, the balance moves by the difference. |
| `POST /api/transactions/{id}/cancel` | Status becomes `cancelled`, `undo_until` is cleared, and if it was approved the charge is reversed. |
| `POST /api/transactions/{id}/settle` | Clears `undo_until`: the member is happy and the purchase is final. |
| `GET /api/transactions/undoable` | The member's purchases still inside their window, newest first. |

When `AUTO_APPROVE_PURCHASES` is off, a purchase is both in the member's undo window and in the admins' pending queue. The rules still hold: cancelling a pending purchase needs no balance change, and an approved one is refunded.

## Payments

A payment is money the member hands over (cash, bank transfer); it raises the balance. Both ways of creating one produce a **pending** `payment` transaction that an admin must approve:

| Endpoint | Who | Notes |
|---|---|---|
| `POST /api/transactions/payment-request` `{amount, note}` | Member | "I paid this much." `created_by_id` is the member. |
| `POST /api/transactions/payment` `{user_id, amount, note}` | Admin | Logs a cash payment for a member. Audited as `payment.create`. Still lands in Pending, so it needs an approval (usually by the same admin right after). |

The amount must be positive and have at most two decimals. A member cannot withdraw a payment request; an admin rejects it instead.

Payments go through the ordinary pending queue and are unrelated to fiscal debts: paying off a **debt** from a closed period uses its own flow (see [Paying a debt](#paying-a-debt)).

## Admin decisions and undo

Code: [services/decisions.py](../backend/app/services/decisions.py). Tests: [test_decision_undo.py](../backend/tests/test_decision_undo.py).

| Endpoint | Effect |
|---|---|
| `GET /api/transactions/pending` | All `pending` transactions (payments, and purchases when auto-approve is off). |
| `PUT /api/transactions/{id}/approve` / `reject` | `DecisionService.decide()` |
| `GET /api/transactions/recently-decided` | Decisions whose undo window is still open ("Just decided" list), newest first. |
| `PUT /api/transactions/{id}/undo-decision` | `DecisionService.undo()` |
| `PUT /api/transactions/{id}/finish-decision` | `DecisionService.finish()`, then sends the message at once. |

**Deciding** locks the row (two admins tapping at once can't both apply it) and requires status `pending` (else 400). It takes effect immediately: status, `approved_by_id`, balance (on approve), and an audit entry `transaction.approve` / `transaction.reject`. It also sets `decided_until = now + UNDO_WINDOW_SECONDS` and `notice_pending = true` if the user should hear about it.

**Undoing** is allowed while `now <= decided_until + GRACE`. It reverses the balance change of an approval, puts the row back to `pending`, clears `approved_by_id`, `decided_until` and `notice_pending`, and records `transaction.undo_decision`. The item reappears in Pending and can be decided again.

**Finishing** closes the window early: `decided_until` is moved to just before `now - GRACE`, so an undo is refused at once, the change is committed, and the held message is sent straight away.

### When the user is told

Only payment decisions produce a message (`NOTICE_EVENTS`): `payment_approved` and `payment_rejected` [message templates](Messaging-and-Newsletters.md). Purchase decisions get the undo window but no message.

The message is **held** until the undo window and its `GRACE` have both passed, so an undone approval is never announced. The `send_decision_notices` job in [scheduler.py](../backend/app/services/scheduler.py) runs every 10 seconds and calls `send_due_notices()`, which sends every row with `notice_pending` whose `decided_until + GRACE` has passed, the same moment after which an undo is refused. Messages held when the backend stopped go out on the first run after a restart. Each row is claimed by clearing `notice_pending` and committing **before** sending, so a crash can lose a message but never send it twice, and a decision undone in the meantime has no flag left to claim. See [Scheduled Jobs](Scheduled-Jobs.md).

## Rewards and games

These create already-approved transactions and are covered on their own pages:

- **Rewards** ([services/rewards.py](../backend/app/services/rewards.py)): each grant creates a `reward_grants` row and an approved `reward` transaction with `+amount`, then credits the balance. Scheduled occurrences are idempotent per user. See [Rewards](Rewards.md).
- **Slot machine** ([routers/slot_machine.py](../backend/app/routers/slot_machine.py)): each spin creates one approved `game` transaction for `win - bet` (bet is a fixed 1.00 €) and a `slot_machine_spins` row linked to it. See [Slot Machine](Slot-Machine.md). `GET /api/transactions/mine` hides `game` rows unless `include_games=true`, so spins don't push everything else out of the latest 50.

### The -50 € blacklist

The "blacklist" is not a stored flag. It is a threshold applied in two places:

- The **leaderboard** page ([LeaderboardPage.tsx](../frontend/src/pages/LeaderboardPage.tsx)) shows users with `balance <= -50` in a "Blacklist" section.
- The **slot machine** refuses to spin (400) when `balance < -49`, so a 1 € losing spin can't take a member below -50 €. The frontend applies the same check before calling the API.

Nothing else is blocked: members can keep buying drinks and paying at any balance.

## The ledger

Code: [services/ledger.py](../backend/app/services/ledger.py), [routers/ledger.py](../backend/app/routers/ledger.py). Tests: [test_ledger.py](../backend/tests/test_ledger.py).

### Why it is "complete"

Originally only purchases and payments (and, from migration 006, rewards) were transactions; slot machine spins and fiscal period resets changed balances directly, so balances could not be explained from history. Migration **009** (`009_complete_ledger`) made the ledger complete:

- Added the transaction types `game` and `adjustment`.
- Backfilled a `game` transaction for every past spin and linked it via `slot_machine_spins.transaction_id`.
- Backfilled an `adjustment` for every past fiscal debt (the reset to 0 when the period closed), dated at the period's close.
- For anything still unexplained (old "reset all" actions, resets of inactive members, older history), added one `adjustment` per affected user labelled *"Opening balance: difference found when every balance change started being recorded"*, so every balance reconciled from that point on.

Since then every flow writes a transaction. `test_every_flow_keeps_balances_reconciled` runs a purchase, a payment, a reward, a fiscal close and a spin, then checks that the rule still holds.

### Adjustments

`record_adjustment(db, user, amount, note, created_by_id)` is for balance changes that are not purchases, payments, rewards or games. It adds an approved `adjustment` transaction (with `created_by_id` and `approved_by_id` set to the admin) and calls `adjust_balance()`. It does not commit. Current callers:

| Caller | Amount | Note |
|---|---|---|
| Fiscal period close ([routers/fiscal.py](../backend/app/routers/fiscal.py)) | `+debt` (resets a negative balance to 0) | `Fiscal period closed: X € moved to your debts` |
| Member deletion ([services/members.py](../backend/app/services/members.py)) | `-balance` (to zero) | `Written off on account deletion` or `Credit forfeited on account deletion` |

### Consistency check

`find_mismatches()` compares, for **every** user (active, deactivated and deleted), `balance` with the sum of their `approved` transactions, both rounded to cents. `run_check()` runs it and stores the result as JSON in the `app_settings` row `ledger_check`: `checked_at`, `users_checked` and a list of mismatches (`user_id`, `user_name`, `balance`, `ledger_total`, `difference`). Mismatches are also logged as a warning.

| How it runs | |
|---|---|
| Nightly | `check_ledger` job at 03:00 UTC ([scheduler.py](../backend/app/services/scheduler.py)) |
| `GET /api/admin/ledger-check` | The stored result of the latest check (`checked_at: null` if it never ran). Admin only. |
| `POST /api/admin/ledger-check` | Runs the check now and returns it. Admin only. |

A mismatch means something changed a balance without a transaction (a bug, or a manual edit in the database). The check only reports it; it never repairs anything. To fix one, find the cause, then record an adjustment for the `difference` with a note that explains it.

## Fiscal periods and debts

Code: [routers/fiscal.py](../backend/app/routers/fiscal.py), [services/fiscal_stats.py](../backend/app/services/fiscal_stats.py).

A fiscal period is an accounting period (in practice a term or year). There is always one open period (`ended_at IS NULL`); the seed creates the first one.

### Closing a period

`POST /api/fiscal-periods/close` (admin):

1. Sets `ended_at = now` on the open period (400 if there is none).
2. For **every user with a negative balance**, including deactivated members (they still owe it, and it must be there if they are approved again):
   - creates a `fiscal_debts` row with `amount = -balance`, status `unpaid`;
   - records an adjustment of `+amount`, which brings the balance to exactly 0.
3. **Positive balances carry over** unchanged into the new period.
4. Creates the next period with `started_at = now`.
5. Records `fiscal_period.close` in the audit log, commits, then sends the `fiscal_period_closed` message to the debtors who are **active**.

The response is `{closed_period_id, debts_created, new_period_id}`.

### Paying a debt

Debts live outside the balance, so paying one does **not** create a transaction or touch the balance; it only changes the debt's status.

```mermaid
stateDiagram-v2
    [*] --> unpaid: period closed
    unpaid --> payment_pending: member requests payment
    payment_pending --> paid: admin approves
    payment_pending --> unpaid: admin rejects
    unpaid --> paid: admin marks paid
    payment_pending --> paid: admin marks paid
    unpaid --> written_off: member deleted
```

| Endpoint | Who | Effect |
|---|---|---|
| `GET /api/my/debts` | Member | Own debts that are `unpaid` or `payment_pending`. |
| `POST /api/fiscal-debts/{id}/request-payment` | Member (owner only) | `unpaid` to `payment_pending`. |
| `GET /api/fiscal-debts/pending` | Admin | All debts in `payment_pending`, across periods. |
| `PUT /api/fiscal-debts/{id}/approve` | Admin | `payment_pending` to `paid`, sets `paid_at`, message `debt_payment_approved`. |
| `PUT /api/fiscal-debts/{id}/reject` | Admin | `payment_pending` back to `unpaid`, message `debt_payment_rejected`. |
| `PUT /api/fiscal-debts/{id}/mark-paid` | Admin | Any status except `paid` / `written_off` to `paid`, message `debt_payment_approved`. |

All three admin actions are audited (`fiscal_debt.approve_payment`, `fiscal_debt.reject_payment`, `fiscal_debt.mark_paid`). Debt decisions have no undo window and their messages are sent immediately.

`written_off` is set only by member deletion: their `unpaid` debts are cancelled (a member with a `payment_pending` debt can't be deleted until it is decided). See [Members Lifecycle](Members-Lifecycle.md).

### Period statistics

`GET /api/fiscal-periods/{id}/stats` (admin) returns `period_stats()`:

| Field | How it's computed |
|---|---|
| `total_purchases`, `total_purchase_amount` | Count and sum (as a positive number) of **approved** purchases with `started_at <= created_at <= ended_at` (or now, for the open period). |
| `purchase_cost`, `purchase_profit`, `margin_pct`, `cost_missing_items` | Profit on those purchases; see below. |
| `total_payments`, `total_payment_amount` | Approved `payment` transactions created in the period. Debt payments are not included (they are not transactions). |
| `total_debt` | Sum of the debts created when **this** period closed. |
| `debt_collected` | Of those, status `paid`. |
| `debt_written_off` | Of those, status `written_off`. |
| `debt_outstanding` | `total_debt - debt_collected - debt_written_off`. |

Transactions are assigned to a period by `created_at`, not by when they were approved. Other endpoints: `GET /api/fiscal-periods` (admin, newest first), `GET /api/fiscal-periods/current` (any active user), `GET /api/fiscal-periods/{id}/debts` (admin, largest first).

## Cost price and profit

Code: [services/profit.py](../backend/app/services/profit.py); added in migration **013**. Tests: [test_profit.py](../backend/tests/test_profit.py).

- `products.cost_price` is what one unit costs the guild. It is optional, set by admins on the product, audited with other product changes, and never shown to members.
- Each purchase copies it into `transactions.unit_cost` when it is created, so a later change to the cost doesn't rewrite past profit. Purchases made before migration 013 (or while the product had no cost price) have `unit_cost = NULL`.

`COST_COLUMNS` are three SQL aggregates that can be selected next to any grouping:

1. **costed revenue**: the sum of `-amount` over purchases **with** a known cost;
2. **cost**: the sum of `unit_cost × quantity` over the same purchases;
3. **cost-missing items**: the sum of `quantity` over purchases **without** a cost.

The `Profit` dataclass accumulates them and derives:

- `profit = costed_revenue - cost`;
- `margin_pct = profit / costed_revenue × 100`, rounded to 0.1;
- `known` is false when no purchase in the group had a cost; then `cost`, `profit` and `margin_pct` are `None` ("cost missing").

A purchase with a missing cost **still counts toward revenue** (`amount` / `total_purchase_amount`) but is left out of cost, profit and margin, so a missing cost never looks like pure profit. Profit and margin are therefore measured only on the costed part of the revenue, and `cost_missing_items` tells the reader how much was left out. Profit appears in the [purchase report](Reports-and-Exports.md), the fiscal period statistics and the CSV exports.

## Checklist for new money flows

- Change balances only via `adjust_balance()`, and always together with an approved transaction (or `record_adjustment()`) in the same commit.
- Store and compute amounts as `Decimal`; accept them with `MoneyIn` and return them with `Money`.
- Lock rows that two requests might change at once (`with_for_update()`), as purchases and decisions do.
- If historic data would no longer reconcile, backfill it in the migration, as 006 and 009 did.
- Run the ledger check (`POST /api/admin/ledger-check`) after trying the flow locally.
