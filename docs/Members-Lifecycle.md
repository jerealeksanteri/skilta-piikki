# Members Lifecycle

A member moves through a small set of states: a Telegram user opens the Mini App and becomes a **pending registration**, an admin **approves** them (or denies them), they can later be **deactivated** and reactivated, and finally a deactivated member can be **deleted**. Deleting anonymizes the member instead of removing the row, so the money they moved through the tab still adds up. This page describes each transition, the rules the backend enforces, and what happens to the member's balance, fiscal debts and history along the way.

Main code:

| Concern | File |
|---|---|
| Endpoints | [routers/users.py](../backend/app/routers/users.py) |
| Deletion logic, history check | [services/members.py](../backend/app/services/members.py) |
| Auto-registration on first request | [auth/telegram.py](../backend/app/auth/telegram.py) |
| `User` model, `approved_at` stamping | [models/user.py](../backend/app/models/user.py) |
| Admin UI | [AdminUsersPage.tsx](../frontend/src/pages/AdminUsersPage.tsx) |
| Confirm texts | [deactivationWarnings.ts](../frontend/src/utils/deactivationWarnings.ts), [memberDeletion.ts](../frontend/src/utils/memberDeletion.ts) |
| Favourites | [routers/favourites.py](../backend/app/routers/favourites.py), [models/user_favourite.py](../backend/app/models/user_favourite.py) |
| Tests | [test_users.py](../backend/tests/test_users.py), [test_member_deletion.py](../backend/tests/test_member_deletion.py), [test_favourites.py](../backend/tests/test_favourites.py) |

## States

There is no `status` column. The state is derived from three columns on `users`:

| State | `is_active` | `approved_at` | `deleted_at` | Shown in admin UI as |
|---|---|---|---|---|
| Pending registration | `false` | `NULL` | `NULL` | "Pending approval" (Approve / Deny) |
| Active member | `true` | set | `NULL` | "Active users" (Promote/Demote, Deactivate) |
| Deactivated member | `false` | set | `NULL` | "Deactivated" (Reactivate / Delete) |
| Deleted (anonymized) | `false` | set | set | Hidden everywhere |
| Denied | row is gone | | | |

`approved_at` (migration [014](../backend/alembic/versions/014_user_approved_at.py)) is what tells a pending registration apart from a deactivated member. It is stamped by a SQLAlchemy `before_insert`/`before_update` listener in [models/user.py](../backend/app/models/user.py) the first time a row is saved with `is_active` not `False`, so every way of becoming active (approval, admin-added, seeds, dev user) records it, and reactivation never changes it. The migration backfilled it with `created_at` for users who were active or had any history.

`deleted_at` was added by migration [015](../backend/alembic/versions/015_member_deletion.py).

```mermaid
stateDiagram-v2
    [*] --> Pending: opens the Mini App
    [*] --> Active: admin adds by Telegram ID
    Pending --> Active: Approve
    Pending --> [*]: Deny (row hard-deleted)
    Active --> Deactivated: Deactivate / Deactivate All
    Deactivated --> Active: Reactivate
    Deactivated --> Deleted: Delete (anonymize)
    Deleted --> [*]
```

## Registration

There is no explicit sign-up endpoint. `get_current_user` in [auth/telegram.py](../backend/app/auth/telegram.py) validates the Telegram init data on every request; if no user has that `telegram_id`, it creates one with `is_active=False` and the Telegram first name, last name and username. On later requests it refreshes those three profile fields from Telegram, so names follow the member's Telegram profile.

An inactive user can only reach endpoints that use `get_current_user` directly (such as `GET /api/me`); everything behind `require_active_user` answers `403 "Your account is pending approval."`. The frontend ([App.tsx](../frontend/src/App.tsx)) shows [PendingApprovalPage](../frontend/src/pages/PendingApprovalPage.tsx) ("Access Pending") for any user with `is_active = false`, so a **deactivated** member sees the same "waiting for admin approval" screen as a new registration.

Admins are not notified of new registrations; they find them under "Pending approval" on the users page. See [Authentication-and-Roles](Authentication-and-Roles.md) for the auth details and the `DEV_MODE` dev user.

### Admin-added members

| Endpoint | Behaviour |
|---|---|
| `POST /api/users` | Creates one member with `telegram_id` and `first_name` (optionally `last_name`, `username`). `409` if the Telegram ID already exists. The member is **active immediately** (column default), so `approved_at` is set. Audited as `user.create` with the identity fields as changes. |
| `POST /api/users/bulk` | Body `{"users": [UserCreate, ...]}`. Silently skips Telegram IDs that already exist and returns only the created users. One `user.bulk_create` audit entry lists the names. There is no UI for this endpoint; it is API-only. |

No "approved" Telegram message is sent for admin-added members.

## Approve, deactivate, reactivate

| Action | Endpoint | Rules | Telegram message |
|---|---|---|---|
| Approve / reactivate | `PUT /api/users/{id}/activate` | none beyond admin | `user_approved` (sent for reactivations too) |
| Deactivate | `PUT /api/users/{id}/deactivate` | can't deactivate yourself | `user_deactivated` |
| Deactivate all | `PUT /api/users/deactivate-all` | only active non-admins | none |
| Promote | `PUT /api/users/{id}/promote` | | `user_promoted` |
| Demote | `PUT /api/users/{id}/demote` | not yourself; at least one *active* admin must remain | `user_demoted` |

Messages are sent after the commit via `send_event_message` and only if the template is enabled; see [Messaging-and-Newsletters](Messaging-and-Newsletters.md). Every action writes an audit entry (`user.activate`, `user.deactivate`, ...) with the `is_active`/`is_admin` change; see [Audit-Log](Audit-Log.md).

**Deactivation keeps the money.** A deactivated member's balance stays as it is. When a fiscal period is closed, *every* negative balance becomes a fiscal debt, deactivated members included (only active members are messaged), so the money is still owed if they come back. See [Money-and-Ledger](Money-and-Ledger.md).

Deactivated members drop out of things that filter on `is_active`: the leaderboard, scheduled reward payouts, manual reward grants, and newsletter audiences. They still appear in the admin users list (and their historical transactions remain in reports).

### Deactivation warnings

Because deactivating doesn't settle anything, the admin UI warns about open money before confirming. [deactivationWarnings.ts](../frontend/src/utils/deactivationWarnings.ts):

- `openMoneyLines(user)` builds one line per open item: unpaid balance (balance < 0), unpaid fiscal debts (`fiscal_debt_total` > 0, which the admin list endpoint computes from debts in `unpaid` or `payment_pending`), and credit (balance > 0).
- `deactivateConfirmText(user)` returns `null` when nothing is open (no confirm dialog is shown), otherwise the lines plus "Are you sure you want to deactivate {name}?".
- `deactivateAllConfirmText(users)` summarises the active non-admins that would be affected: how many still owe and how much, how many have unpaid fiscal debts, how many have credit, and ends with "Balances and debts are kept."

### Deactivate All ("reset all")

"Deactivate All Users" at the bottom of the users page calls `PUT /api/users/deactivate-all`. It does exactly what single deactivation does, for every active non-admin member: balances are kept, no adjustments are written, and **no Telegram messages are sent** (so nobody is messaged en masse). One `user.deactivate_all` audit entry records the count.

History: this used to be `DELETE /users/all` ("reset all"), which also zeroed every non-admin balance with ledger adjustments, writing off unpaid tabs without creating debts. Commit `a32e283` (issue #64) replaced it. Old audit entries still use the action `user.reset_all`, and the audit page keeps the label "Reset all members" for them.

## Deny

`DELETE /api/users/{id}/deny` hard-deletes the row. It is only for registrations that never became members:

| Check | Response |
|---|---|
| User is active | `400 Cannot deny an active user` |
| User is the admin | `400 Cannot deny yourself` |
| `approved_at` is set (a former member) | `409 ... deactivate or delete them instead` |
| `has_history()` finds transactions, fiscal debts, spins or reward grants | `409 This user has history ... and can't be removed` |

The audit entry (`user.deny`) is written before the delete and keeps the name as its label. The member's favourites go with the row (`ON DELETE CASCADE`). If the person opens the app again, they register anew as pending.

## Delete (anonymize)

Deleting is for deactivated former members whose history must be kept. The row is never removed: their transactions, fiscal debts, spins and reward grants keep pointing at it, so reports, fiscal period stats, exports and the ledger stay correct.

### Preview and blockers

The UI first calls `GET /api/users/{id}/deletion-preview`, which returns:

```json
{ "balance": -12.5, "fiscal_debt_to_write_off": 30.0, "blockers": [] }
```

`deletion_preview()` in [services/members.py](../backend/app/services/members.py) collects blockers. Any blocker stops the delete (`DELETE` answers `409` with the blockers joined by `; `):

| Blocker | Why |
|---|---|
| Deleting yourself | |
| Member is active | "Deactivate the member first" |
| `approved_at` is `NULL` | It's a pending registration; use Deny |
| Member is an admin | "Demote the member first" (an inactive admin still has `is_admin`) |
| Pending transactions | Approve or reject them first |
| Fiscal debts in `payment_pending` | A payment is waiting for approval |
| Approved/rejected transactions still inside their undo window (`decided_until` + grace) | An undo would move the balance again after the write-off |

If there are blockers, the UI shows them in a toast. Otherwise it shows the confirm text from [memberDeletion.ts](../frontend/src/utils/memberDeletion.ts), listing what will be written off or forfeited and that history stays as "Deleted member #id".

### What `DELETE /api/users/{id}` does

`delete_member()` runs in one transaction, with the user row locked (`SELECT ... FOR UPDATE`):

1. **Balance.** A negative balance is written off with an `adjustment` transaction of `+|balance|`, note "Written off on account deletion". A positive balance (credit) is forfeited with an adjustment of `-balance`, note "Credit forfeited on account deletion". Either way the balance ends at `0.00` and the ledger still reconciles. The adjustment's `created_by_id` is the admin.
2. **Fiscal debts.** Every `unpaid` debt becomes `written_off` (a status added by migration 015). `paid` debts are untouched. A written-off debt can't be marked paid afterwards (`400`), and fiscal period stats count written-off debt separately from collected and outstanding debt.
3. **Audit log scrub.** The member's identity is removed from past audit entries while the entries themselves stay:
   - entries where they were the actor get `actor_name` = the deleted label;
   - entries targeting the user row get the label, and identity fields in `changes` (`telegram_id`, `first_name`, `last_name`, `username`, e.g. from `user.create`) become `{"from": "[removed]", "to": "[removed]"}`;
   - transaction and fiscal-debt entries labelled "Payment 5.00 € · Name" / "Debt 5.00 € · Name" get everything after the last `· ` replaced, which also covers names the member had before a Telegram rename.
4. **Anonymize the row.** `first_name = "Deleted member #<id>"`, `last_name` and `username` cleared, `telegram_id = -id` (the column is unique and NOT NULL; a negative value is never a real Telegram ID and frees the real one), `deleted_at = now`.
5. **Audit.** One `user.delete` entry with a note such as "Member deleted and anonymized; 12.50 € balance written off, 30.00 € fiscal debts written off". The note never contains the person's name.

After deletion:

- `_get_user()` treats deleted members as not found, so activate/deactivate/delete etc. answer `404`; `GET /api/users` hides them.
- `send_event_message` and `send_bulk_event_message` skip users with `deleted_at` set, since their `telegram_id` isn't real.
- The person's real Telegram ID is free again: if they open the app, they register as a brand-new pending user.
- Their historical rows (transactions, spins, grants, debts) show up under "Deleted member #id" in reports and admin views.
- Their favourites rows are left in place (nothing reads them any more).

## Favourites

Members can star products; starred products appear in a "Favourites" section at the top of the drinks grid ([ProductGrid.tsx](../frontend/src/components/ProductGrid.tsx), wired from [HomePage.tsx](../frontend/src/pages/HomePage.tsx)).

Table `user_favourites` (migration [012](../backend/alembic/versions/012_user_favourites.py)): composite primary key `(user_id, product_id)`, both foreign keys `ON DELETE CASCADE`, plus `created_at`.

| Endpoint | Behaviour |
|---|---|
| `GET /api/favourites` | Sorted list of the caller's favourite product IDs. |
| `PUT /api/favourites/{product_id}` | Stars a product (idempotent). `404` for an unknown product. Returns the new ID list. |
| `DELETE /api/favourites/{product_id}` | Unstars (idempotent). Returns the new ID list. |

All three require an active member (`require_active_user`); favourites are per member and not audited.
