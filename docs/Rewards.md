# Rewards

Rewards are money credited to members' balances by the organisation: a one-off thank-you to a few helpers, or a recurring allowance (daily, weekly, monthly, yearly) paid automatically to everyone or to a chosen group. Admins define a reward once; each payout is a **grant**, recorded both as a `reward_grants` row and as an approved `reward` transaction, so it shows in the member's history and the ledger reconciles. Recurring payouts are made by an hourly background job.

Main code:

| Concern | File |
|---|---|
| Models | [models/reward.py](../backend/app/models/reward.py), [models/reward_grant.py](../backend/app/models/reward_grant.py) |
| Granting and notifying | [services/rewards.py](../backend/app/services/rewards.py) |
| Schedule maths | [services/reward_schedule.py](../backend/app/services/reward_schedule.py) |
| Recurring job | [services/scheduler.py](../backend/app/services/scheduler.py) (see [Scheduled-Jobs](Scheduled-Jobs.md)) |
| Endpoints | [routers/rewards.py](../backend/app/routers/rewards.py), [schemas/reward.py](../backend/app/schemas/reward.py) |
| Migrations | [002_add_rewards.py](../backend/alembic/versions/002_add_rewards.py), [006_reward_schedule_and_ledger.py](../backend/alembic/versions/006_reward_schedule_and_ledger.py) |
| Admin UI | [AdminRewardsPage.tsx](../frontend/src/pages/AdminRewardsPage.tsx) |
| Tests | [test_rewards.py](../backend/tests/test_rewards.py) |

## Data model

### `rewards`

| Column | Meaning |
|---|---|
| `name`, `description` | Shown to admins; `name` is also copied into grants, transaction notes and the Telegram message. |
| `amount` | `Numeric(10,2)`, must be > 0. Credited per member per grant. |
| `reward_type` | `one_time` or `recurring` (check constraint). |
| `recurrence_frequency` | `daily`, `weekly`, `monthly`, `yearly`; `NULL` for one-time rewards. |
| `schedule_anchor` | Recurring only. Occurrence *n* is the anchor plus *n* periods. |
| `next_grant_date` | Recurring only. The next occurrence the job will pay out (naive UTC). |
| `assigned_user_ids` | JSON array in a `Text` column, e.g. `"[1,2,3]"`. `"[]"` means every active member. Only used for recurring payouts. |
| `is_active` | `false` = soft-deleted / paused. |
| `created_by_id`, `created_at`, `updated_at` | Bookkeeping. `created_by_id` has no foreign key. |

### `reward_grants`

One row per member per payout. The reward's name and amount are copied (denormalized) so history stays correct after the reward is edited.

| Column | Meaning |
|---|---|
| `reward_id`, `user_id` | Foreign keys. |
| `transaction_id` | The approved `reward` transaction that credited the balance. |
| `reward_name`, `amount`, `note` | Snapshot at grant time; `note` is the admin's optional note on manual grants. |
| `granted_at` | When it was paid. |
| `granted_by_scheduler` | `true` for recurring payouts. |
| `scheduled_for` | The occurrence a scheduled grant pays (`NULL` for manual grants). |

The unique constraint `uq_reward_grants_occurrence (reward_id, user_id, scheduled_for)` means a member can receive each scheduled occurrence only once. Manual grants have `scheduled_for = NULL`, and since `NULL`s are distinct in PostgreSQL, they are not restricted.

### Migration history

- **002** created both tables (amounts as `Float` at the time; migration 007 moved all money to `Numeric`).
- **006** added `schedule_anchor` (backfilled from `next_grant_date`), `scheduled_for` and the unique constraint, `transaction_id`, and the `reward` transaction type. It backfilled one approved `reward` transaction for every existing grant, so old grants appear in members' histories and in the ledger.

## How a grant hits the balance

`RewardService.grant()` is the only place grants are created. For each target member it:

1. creates a `Transaction(type="reward", amount=reward.amount, status="approved", note=reward.name or "name — note")`, with `created_by_id` = the admin for manual grants and `NULL` for scheduled ones;
2. creates the `RewardGrant` linked to it;
3. calls `adjust_balance(db, user, amount)`, an atomic `UPDATE users SET balance = balance + :delta`, so concurrent purchases can't overwrite it.

It doesn't commit; the caller commits, and only then calls `RewardService.notify()`, which sends the `reward_granted` template (`{user}`, `{reward_name}`, `{amount}`) to each grantee through `send_bulk_event_message`. A failed message can never undo a committed grant, and a rolled-back grant is never announced. Because every grant is an approved transaction, the nightly ledger check (balance = sum of approved transactions) covers rewards; see [Money-and-Ledger](Money-and-Ledger.md).

For scheduled grants, `grant()` first drops members who already have a grant for that `(reward, scheduled_for)`, so re-running an occurrence pays only those who were missed.

## One-time rewards

A one-time reward is a template; nothing happens until an admin grants it.

`POST /api/rewards/grant` with `{"reward_id", "user_ids": [...], "note"?}`:

- the reward must exist, be active and be `one_time` (`404` / `400` otherwise);
- every listed user must exist and be **active**, or the whole request fails with `400`;
- `assigned_user_ids` on the reward is ignored here; the admin picks recipients per grant;
- one `reward.grant` audit entry records the amount, recipients and note.

The same one-time reward can be granted any number of times.

## Recurring rewards

### Scheduling

All datetimes are naive UTC. Occurrences are always computed from the fixed `schedule_anchor` rather than "last run + one period", so the schedule never drifts:

- `daily` / `weekly`: anchor + n days / weeks.
- `monthly`: same day of month, clamped to the month's last day. A reward anchored on 31 January pays on 28 Feb, 31 Mar, 30 Apr, ... and returns to the 31st whenever the month has one.
- `yearly`: twelve months; a 29 February anchor pays on 28 February in non-leap years.

`next_occurrence_after(anchor, frequency, after)` returns the first occurrence strictly later than `after`.

When the schedule starts:

| Situation | `schedule_anchor` | first `next_grant_date` |
|---|---|---|
| Created with `start_at` | `start_at` | `start_at` itself (first payout at the start date) |
| Created without `start_at` | now | one period from now |
| Frequency changed via `PUT` | now (restarted) | one period from now |
| Reactivated (`is_active` false → true) | unchanged | next occurrence after now; **missed periods are not paid** |

`start_at` is only allowed for recurring rewards, may carry any UTC offset (it is converted to naive UTC), and may be at most 5 minutes in the past (`START_AT_TOLERANCE`, so picking "now" in the UI still works). The admin UI shows a hint under the start date, e.g. "First grant <date>, then every month (last day of shorter months)", or "Empty = first grant one month from now".

### The hourly job

`process_recurring_rewards` runs at minute 0 of every hour (see [Scheduled-Jobs](Scheduled-Jobs.md)). It:

1. loads the IDs of active recurring rewards with `next_grant_date <= now`;
2. for each reward, in its own session, repeatedly: locks the reward row (`FOR UPDATE SKIP LOCKED`), grants the current occurrence to `target_users()` (active members, filtered by `assigned_user_ids` unless it's empty), advances `next_grant_date` to the next occurrence after the one just paid, **commits**, then notifies. It loops until the reward is no longer due;
3. records a run summary in `app_settings` under `reward_scheduler_last_run`.

Consequences:

- **Catch-up.** If the server was down for three daily occurrences, the next run pays three separate grants (each with its own `scheduled_for`) and moves `next_grant_date` past now. This differs from reactivation, which deliberately skips missed periods.
- **Idempotent.** The `SKIP LOCKED` lock, the "already granted" filter and the unique constraint together mean an occurrence can't be paid twice, even with several processes running the job.
- **Failure isolation.** If anything fails for a reward, that reward's current occurrence is rolled back (nothing granted, nothing sent), its ID is recorded as failed, the job continues with the next reward, and the occurrence is retried on the next hourly run.
- A reward whose targets are all inactive still advances its schedule; the occurrence just pays nobody.
- Member eligibility is evaluated at payout time: someone deactivated before an occurrence doesn't get it.
- Scheduled grants don't produce audit log entries; they're visible in grant history with `granted_by_scheduler = true`.

### Scheduler status

`GET /api/rewards/scheduler-status` reads the stored run summary and reports a `state` for the admin page:

| `state` | Condition | Admin page shows |
|---|---|---|
| `never` | No run recorded | "Scheduler hasn't run yet" |
| `stale` | Last run finished more than 2 hours ago (`SCHEDULER_STALE_AFTER`) | Warning: check that the backend is running |
| `failing` | Last run had failed reward IDs | Warning naming the failed rewards |
| `ok` | Otherwise | Last run time and number of payouts |

It also returns `next_run_at` from the in-process APScheduler job (`null` if this process has no scheduler running), `due_rewards`, `occurrences_granted` and `failed_reward_ids` from the last run.

## Editing and deleting

`PUT /api/rewards/{id}` accepts any of `name`, `description`, `amount`, `recurrence_frequency` (recurring only), `assigned_user_ids`, `is_active`. Changes apply to future grants only; past grants keep their snapshot. An audit entry `reward.update` lists only the changed fields.

`DELETE /api/rewards/{id}` is a soft delete: it sets `is_active = false` (`reward.deactivate`). Grant history is kept. The reward can be reactivated with `PUT ... {"is_active": true}`.

Assigned user IDs are checked to exist on create and update, but not to be active; inactive ones are just skipped at payout time.

## Endpoints

All require an admin.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/rewards` | All rewards, newest first, active and inactive. |
| `GET` | `/api/rewards/{id}` | One reward. |
| `POST` | `/api/rewards` | Create (`RewardCreate`, optional `start_at` for recurring). |
| `PUT` | `/api/rewards/{id}` | Update. |
| `DELETE` | `/api/rewards/{id}` | Deactivate. |
| `POST` | `/api/rewards/grant` | Manually grant a one-time reward. |
| `GET` | `/api/rewards/grants?limit=100` | Recent grants, newest first. |
| `GET` | `/api/rewards/grants/user/{user_id}` | All grants for one member. |
| `GET` | `/api/rewards/scheduler-status` | Health of the hourly job. |

The `/rewards/grant*` and `/rewards/scheduler-status` routes are declared before `/rewards/{reward_id}` so FastAPI doesn't try to parse `grants` as an ID.

## Admin UI

[AdminRewardsPage.tsx](../frontend/src/pages/AdminRewardsPage.tsx) has three tabs: **One-Time Rewards** (create, grant to selected members with an optional note), **Recurring Rewards** (create with frequency, optional start date and assigned members; shows the next grant time and the scheduler status banner), and **Grant History** (the 50 most recent grants, marking scheduled ones). Members see their grants as `reward` entries in their transaction history and get the `reward_granted` Telegram message if that template is enabled.
