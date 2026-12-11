# Audit Log

The audit log records admin actions: who did what to which object, which fields changed from what to what, and an optional free-text note. Entries are written in the same database transaction as the change they describe, so a rolled-back change leaves no entry. Admins browse the log on the "🧾 Audit Log" page, filtered by admin or action. Member self-service actions (purchases, payment requests, spins) are not audited; they are in the transaction ledger instead.

Main code:

| Concern | File |
|---|---|
| Model | [models/audit_log.py](../backend/app/models/audit_log.py) |
| Writing entries | [services/audit.py](../backend/app/services/audit.py) |
| Reading entries | [routers/audit.py](../backend/app/routers/audit.py), [schemas/audit.py](../backend/app/schemas/audit.py) |
| Migration | [008_add_audit_log.py](../backend/alembic/versions/008_add_audit_log.py) |
| Admin UI | [AdminAuditLogPage.tsx](../frontend/src/pages/AdminAuditLogPage.tsx) |
| Tests | [test_audit_log.py](../backend/tests/test_audit_log.py), [test_member_deletion.py](../backend/tests/test_member_deletion.py) (scrubbing) |

## Record format

Table `audit_log` (migration 008):

| Column | Type | Meaning |
|---|---|---|
| `id` | int PK | Also the pagination cursor. |
| `actor_id` | int, FK `users.id` `ON DELETE SET NULL`, indexed | The admin. `NULL` if the actor row was removed or for a system action. |
| `actor_name` | string | The actor's first name **copied** at the time, so the log stays readable if the user is renamed or removed. `"System"` when there is no actor. |
| `action` | string, indexed | `<category>.<verb>`, e.g. `transaction.approve`. |
| `target_type` | string, nullable | The target model's table name, e.g. `users`, `transactions`, `rewards`. |
| `target_id` | int, nullable | The target row's id (no foreign key). |
| `target_label` | string, nullable | Human-readable target, copied at the time, e.g. `Payment 5.00 € · Matti`. |
| `changes` | text (JSON), nullable | `{"field": {"from": old, "to": new}}`, only for fields that changed. |
| `note` | text, nullable | Free-form summary, e.g. "Delivered to 41 of 42". |
| `created_at` | datetime, indexed | Naive UTC. |

Values in `changes` are made JSON-safe by `_jsonable()`: `Decimal` money becomes a string in cents (`"1.20"`, not `1.2`), dates and datetimes become ISO strings. A creation is recorded as changes from `null` (`diff({}, snapshot(...))`), which the UI shows without the "from" side.

## Writing entries

[services/audit.py](../backend/app/services/audit.py) provides three helpers:

```python
before = snapshot(product, "name", "price")
product.price = data.price
record(db, admin, "product.update", product, label=product.name,
       changes=diff(before, snapshot(product, "name", "price")))
db.commit()
```

- `snapshot(obj, *fields)`: current values of some attributes, JSON-ready.
- `diff(before, after)`: only the fields whose values differ.
- `record(db, actor, action, target=None, *, label=None, changes=None, note=None)`: adds an `AuditLog` to the session **without committing**. `target` is any model with an `id`; its `__tablename__` becomes `target_type`.

Conventions:

- Call `record()` before the endpoint's `db.commit()`, never in a separate transaction.
- Skip the entry when nothing changed (e.g. `product.update`, `reward.update`, `message_template.update` only record if `diff` is non-empty).
- Put the target's name in `label`; the log must be readable without joining other tables.

## What is audited

| Category | Actions | Recorded in |
|---|---|---|
| `user` | `user.create`, `user.bulk_create`, `user.activate`, `user.deactivate`, `user.deactivate_all`, `user.promote`, `user.demote`, `user.deny`, `user.delete` (and legacy `user.reset_all`) | [routers/users.py](../backend/app/routers/users.py), [services/members.py](../backend/app/services/members.py) |
| `payment` | `payment.create` (admin logs a payment for a member) | [routers/transactions.py](../backend/app/routers/transactions.py) |
| `transaction` | `transaction.approve`, `transaction.reject`, `transaction.undo_decision` | [services/decisions.py](../backend/app/services/decisions.py) |
| `product` | `product.create`, `product.update`, `product.deactivate` | [routers/products.py](../backend/app/routers/products.py) |
| `reward` | `reward.create`, `reward.update`, `reward.deactivate`, `reward.grant` (manual grants) | [routers/rewards.py](../backend/app/routers/rewards.py) |
| `fiscal_period` | `fiscal_period.close` | [routers/fiscal.py](../backend/app/routers/fiscal.py) |
| `fiscal_debt` | `fiscal_debt.approve_payment`, `fiscal_debt.reject_payment`, `fiscal_debt.mark_paid` | [routers/fiscal.py](../backend/app/routers/fiscal.py) |
| `message_template` | `message_template.update` | [routers/messages.py](../backend/app/routers/messages.py) |
| `newsletter` | `newsletter.send` | [services/newsletters.py](../backend/app/services/newsletters.py) |
| `slot_machine` | `slot_machine.toggle` | [routers/slot_machine.py](../backend/app/routers/slot_machine.py) |
| `report` | `report.export` (CSV/Excel export requested) | [routers/exports.py](../backend/app/routers/exports.py) |

Not audited:

- Anything a member does for themselves: purchases and their undo, payment requests, fiscal debt payment submissions, slot machine spins, favourites. These are visible as transactions; see [Money-and-Ledger](Money-and-Ledger.md).
- Background jobs: scheduled reward payouts (visible in reward grant history), the nightly ledger check, sending held decision messages. `record()` supports `actor=None` ("System"), but no code path uses it today.
- Finishing a decision's undo window early.
- Running the ledger check manually.

When adding an admin endpoint, add a `record()` call and, for a new action, a readable label in `ACTION_LABELS` in [AdminAuditLogPage.tsx](../frontend/src/pages/AdminAuditLogPage.tsx) (unknown actions are shown by their raw name).

## Deleted members

When a member is deleted, their identity is scrubbed from existing entries while the entries themselves are kept: `actor_name` and `target_label` become "Deleted member #id", identity fields inside `changes` become `"[removed]"`, and "… · Name" suffixes on their transaction and debt entries are replaced. A denied registration is hard-deleted, but its `user.deny` entry keeps the name in its label. See [Members-Lifecycle](Members-Lifecycle.md#delete-anonymize).

## Reading the log

Both endpoints require an admin.

`GET /api/admin/audit-log`

| Query parameter | Meaning |
|---|---|
| `actor_id` | Only this admin's actions. |
| `action` | An exact action (`user.promote`) or, without a dot, a whole category (`user` matches `user.*`). |
| `before_id` | Keyset pagination: only entries with a smaller id. Pass the last entry's id to get the next page. |
| `limit` | 1–200, default 50. |

Returns `{"entries": [...], "has_more": bool}`, newest first (ordered by `id` descending). Each entry has the columns above, with `changes` parsed back into an object.

`GET /api/admin/audit-log/filters` returns the admins (`{id, name}`) and the distinct actions that occur in the log, for the filter menus.

### Admin page

[AdminAuditLogPage.tsx](../frontend/src/pages/AdminAuditLogPage.tsx) (`/admin/audit-log`) shows two filters: by admin and by action, where actions are grouped under their category (Members, Payments, Transactions, Products, Rewards, ...). Each row shows a readable action label, the target label, the actor and time, the changed fields as `Field: old → new` (money fields formatted as euros, booleans as yes/no, long values cut at 80 characters), and the note. "Load more" fetches the next page with `before_id`.

The log is append-only: there is no endpoint to edit or delete entries, and no retention or cleanup job.
