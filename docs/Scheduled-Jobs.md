# Scheduled Jobs

The backend runs three background jobs in-process with APScheduler: paying out recurring rewards every hour, checking every balance against the ledger every night, and sending held approve/reject messages every 10 seconds. There is no separate worker, cron container or message queue; the jobs run in a thread pool inside the same process as the API, started and stopped by FastAPI's lifespan. This page lists each job and discusses what happens when more than one backend process runs.

Main code:

| Concern | File |
|---|---|
| Jobs and scheduler setup | [services/scheduler.py](../backend/app/services/scheduler.py) |
| Lifespan (start/stop) | [main.py](../backend/app/main.py) |
| Reward payout logic | [services/rewards.py](../backend/app/services/rewards.py), [services/reward_schedule.py](../backend/app/services/reward_schedule.py) |
| Ledger check | [services/ledger.py](../backend/app/services/ledger.py) |
| Held decision messages | [services/decisions.py](../backend/app/services/decisions.py) |
| Tests | [test_rewards.py](../backend/tests/test_rewards.py), [test_ledger.py](../backend/tests/test_ledger.py), [test_decision_undo.py](../backend/tests/test_decision_undo.py) |

## Startup and shutdown

`lifespan()` in [main.py](../backend/app/main.py) does, in order, on startup:

1. `run_migrations()`: `alembic upgrade head`;
2. `seed()`: default products, bootstrap admins from `ADMIN_TELEGRAM_IDS`, first fiscal period, message templates;
3. `start_scheduler()`: registers the three jobs and starts the scheduler.

On shutdown it calls `stop_scheduler()`, i.e. `scheduler.shutdown()`, which by default waits for jobs that are currently running to finish.

The scheduler is a module-level `BackgroundScheduler(timezone="UTC")` (APScheduler 3.10). Jobs run on its default thread pool, and each job opens and closes its own `SessionLocal()` sessions; nothing is shared with request handling. Job state lives only in memory (no job store), so schedules are recreated from code at every start.

The test suite does not start the scheduler: tests call the job functions directly with a patched clock and session.

## Jobs

| Job id | Function | Trigger | Options |
|---|---|---|---|
| `process_recurring_rewards` | `process_recurring_rewards()` | `CronTrigger(minute=0)`: every hour on the hour, UTC | `misfire_grace_time=300`, `coalesce=True`, `max_instances=1` |
| `check_ledger` | `check_ledger()` | `CronTrigger(hour=3, minute=0)`: 03:00 UTC daily | `misfire_grace_time=3600`, `coalesce=True` |
| `send_decision_notices` | `send_decision_notices()` | `IntervalTrigger(seconds=10)` | `coalesce=True`, `max_instances=1` |

All three catch and log their own exceptions, so a failing run never stops the scheduler.

### `process_recurring_rewards` (hourly)

Pays every active recurring reward whose `next_grant_date` has passed.

1. Loads the IDs of due rewards (`is_active`, `reward_type = 'recurring'`, `next_grant_date <= now`).
2. For each reward, `_process_reward()` loops: lock the reward row with `SELECT ... FOR UPDATE SKIP LOCKED`, grant the occurrence to its target members, advance `next_grant_date` from the schedule anchor, **commit**, then send `reward_granted` messages. It repeats until the reward is no longer due, so missed occurrences (server down) are paid one by one.
3. A reward that raises is rolled back and listed in `failed_reward_ids`; the job moves on, and the reward is retried at the next hourly run.
4. `_record_run()` stores `{finished_at, due_rewards, occurrences_granted, failed_reward_ids}` as JSON in `app_settings` under `reward_scheduler_last_run`.

`GET /api/rewards/scheduler-status` turns that summary into `ok` / `failing` / `stale` (no run for over 2 hours) / `never` for the admin rewards page, and adds `next_run_at` from this process's job. Details: [Rewards](Rewards.md#the-hourly-job).

Because pending occurrences are tracked in the data (`next_grant_date`), not by the scheduler, a missed hourly run loses nothing: the next run catches up. The misfire grace only decides whether a run that was late by up to 5 minutes still happens.

### `check_ledger` (nightly)

Calls `ledger.run_check()`, which compares every user's `balance` with the sum of their approved transactions and stores `{checked_at, users_checked, mismatches}` in `app_settings` under `ledger_check`. Mismatches are logged as a warning. Admins see the latest result via `GET /api/admin/ledger-check` and can run the same check on demand with `POST /api/admin/ledger-check`. It only reports; it never corrects balances. See [Money-and-Ledger](Money-and-Ledger.md).

### `send_decision_notices` (every 10 s)

When an admin approves or rejects a payment, the member's Telegram message is held until the undo window (`UNDO_WINDOW_SECONDS`, default 60 s) and its 5-second grace period have passed, so an undone decision is never announced. This job calls `decisions.send_due_notices()`, which repeatedly picks the oldest transaction with `notice_pending = true` and `decided_until < now - GRACE` (`FOR UPDATE SKIP LOCKED`), clears the flag and commits, and only then sends the message. Claiming before sending means a crash can lose a message but never send it twice. The first run after a restart sends anything that was held when the process stopped. See [Messaging-and-Newsletters](Messaging-and-Newsletters.md#event-messages).

## Running more than one backend process

Every process that runs the FastAPI lifespan starts its own scheduler. That includes multiple uvicorn `--workers` as well as multiple pods/replicas. The [Dockerfile](../backend/Dockerfile) starts a single uvicorn process, so one container means one scheduler. With more:

| Job | Effect of N copies running | Safe? |
|---|---|---|
| `process_recurring_rewards` | Copies race for the same reward rows. `SKIP LOCKED` lets only one handle a reward at a time; the others skip it, and once it commits the reward is no longer due. The "already granted for this occurrence" check and the unique constraint `(reward_id, user_id, scheduled_for)` back this up. | Yes, no double payouts. |
| ↳ run summary | Each copy overwrites `reward_scheduler_last_run`, so a copy that found nothing to do can overwrite the summary of the copy that paid out (the status then says 0 payouts). The two first-ever inserts of the row can also collide on the primary key; that is caught and logged. | Cosmetic. |
| ↳ `next_run_at` | Reported from the process that answers the HTTP request. | Cosmetic. |
| `check_ledger` | Runs N times at 03:00 and stores the same result N times; concurrent first inserts of the `ledger_check` row can collide on the primary key (logged as "Ledger check failed"). | Harmless. |
| `send_decision_notices` | `SKIP LOCKED` plus claim-then-send means each held message is claimed by exactly one copy. | Yes, no duplicates. |

So the jobs themselves were written to tolerate several copies. The bigger concerns with multiple replicas are in the same lifespan:

- **Migrations** run on every process at startup. Two pods starting together on a release with a new migration both run `alembic upgrade head`; Alembic has no lock, so this can fail or half-apply. Roll out one replica first, or move migrations into a separate step, before scaling out.
- **Seeding** (`seed()`) uses check-then-insert without locks; concurrent first starts can try to insert the same admin or templates.
- **Wasted work**: each copy polls the database every 10 seconds for held messages.

If the backend is ever scaled out, the cleanest fix is to run the scheduler (and migrations) in exactly one process, e.g. behind an environment flag, rather than relying on the row locks alone.

## Adding a job

1. Write a function in [scheduler.py](../backend/app/services/scheduler.py) that opens its own `SessionLocal()`, catches and logs exceptions, rolls back on error and closes the session.
2. Make it safe to run concurrently in several processes (row locks with `SKIP LOCKED`, idempotency keys or unique constraints), as the existing jobs are.
3. Register it in `start_scheduler()` with a stable `id`, `replace_existing=True`, and `coalesce=True` unless every missed run matters.
4. If admins need to see whether it is healthy, store a run summary in `app_settings` like `_record_run()` does.
5. Test the function directly with a patched session and clock, as in [test_rewards.py](../backend/tests/test_rewards.py).
