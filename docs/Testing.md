# Testing

The backend has a pytest suite (about 200 tests, a few seconds to run) that drives the FastAPI app through `TestClient` against a fresh in-memory SQLite database per test, with authentication replaced by a fixture. Code style is enforced with ruff. The frontend has no automated tests; its checks are the TypeScript compiler, ESLint and a production build. CI runs all of these on every pull request to `main`.

## Backend tests

### Running

Tests run with [uv](https://docs.astral.sh/uv/), which installs Python 3.12 and the locked dependencies (including the `dev` group with pytest and ruff) on first use. No database server, Docker or `.env` is needed.

```bash
cd backend
uv run pytest                                   # whole suite
uv run pytest tests/test_reports.py             # one file
uv run pytest tests/test_reports.py::test_empty_window_returns_zeroes   # one test
uv run pytest -k undo                           # tests whose name matches
uv run pytest -x -q                             # stop at first failure, quiet
```

There is no `[tool.pytest]` section in [`pyproject.toml`](../backend/pyproject.toml); pytest uses its defaults and finds the tests in [`backend/tests`](../backend/tests). Run it from `backend/` so `app` is importable and settings resolve the same way as in CI.

Two warnings are expected and harmless: pydantic-settings reports that `/run/secrets` does not exist (it is the production secrets directory), and pydantic reports a deprecated class-based config.

> Settings are read from real environment variables and from `backend/.env` if present. `BOT_TOKEN` is empty in a clean checkout, so any code path that is not stubbed only logs "BOT_TOKEN not set" instead of calling Telegram. Don't run the suite with a real `BOT_TOKEN` exported in your shell.

### How the test environment is built

Everything lives in [`tests/conftest.py`](../backend/tests/conftest.py).

| Fixture | What it provides |
|---|---|
| `db` | A SQLAlchemy session on a brand-new in-memory SQLite database (`sqlite://` with `StaticPool`, so every connection sees the same in-memory DB). Tables come from `Base.metadata.create_all()` after `import app.models` registers every model. Closed and disposed after the test, so tests share nothing. |
| `make_user(name, is_admin=False, is_active=True)` | Factory that inserts a `User` with a unique fake `telegram_id` (1001, 1002, ...) and returns it. |
| `make_product(name, price, emoji="🍺")` | Factory that inserts a `Product`. |
| `make_purchase(user, product, quantity, created_at, status="approved", amount=None)` | Factory that inserts a purchase `Transaction` directly, by default with `amount = -(price × quantity)`. It does **not** touch the user's balance; use the API when you need the ledger to stay consistent. |
| `client_as(user)` | Factory returning a `TestClient` that acts as `user`. It sets `app.dependency_overrides` so `get_db` yields the test session and `get_current_user` returns the given user, and clears the overrides after the test. |

What this means in practice:

- **Database:** SQLite, not PostgreSQL. Alembic migrations are not run; the schema is created straight from the models. Migration files and anything PostgreSQL-specific (row locks, the `timezone=UTC` session option) are therefore not exercised by the suite; `test_utc_timestamps.py` only checks that the PostgreSQL connect arguments are built correctly. See [Data-Model](Data-Model.md).
- **Auth:** Telegram init data validation is bypassed entirely by overriding `get_current_user`. `require_active_user` and `require_admin` still run on top of it, so a user made with `is_active=False` gets a 403 from member endpoints and a non-admin gets a 403 from admin endpoints. That is how the "is admin only" tests work. See [Authentication-and-Roles](Authentication-and-Roles.md).
- **App startup:** `TestClient(app)` is created without a `with` block, so the FastAPI lifespan never runs: no migrations, no seed data, no APScheduler. Scheduler jobs are tested by calling them directly (see `run_scheduler` in `test_rewards.py`).
- **Time:** services that depend on the clock expose a module-level `now` / `utcnow` function, and tests replace it with `monkeypatch` (the `clock` fixtures in `test_purchase_undo.py` and `test_decision_undo.py`, `rewards_router.utcnow` in `test_rewards.py`). There is no freezegun.
- **Outgoing Telegram messages:** tests that care about messages monkeypatch the sending function (`app.services.messaging.send_message`, `send_event_message`, `send_bulk_event_message`, or `newsletters.send_message`) to append to a list, and assert on that list.

### Test files

| File | Covers |
|---|---|
| [`test_audit_log.py`](../backend/tests/test_audit_log.py) | Audit entries for product edits (only changed fields, none when nothing changed), approvals / rejections, role changes, denied users, fiscal close and slot toggle; rolled-back changes leave no entry; list filters and paging; admin-only access. See [Audit-Log](Audit-Log.md) |
| [`test_decision_undo.py`](../backend/tests/test_decision_undo.py) | The admin decision undo window: approval applies at once but the notification is held until the grace period is over too; an undo in the grace period is never announced; undo restores the pending state and sends nothing; re-deciding; the window closing after its grace period; `recently-decided`; notices still sent after a restart; purchases get the window but no message; `finish-decision` sends at once; undo is admin-only |
| [`test_exports.py`](../backend/tests/test_exports.py) | CSV exports: Finnish Excel and standard formats, transaction export in local time and safe against formula injection, fiscal periods and debts, auditing, signed-link checks, admin-only, bad requests, cancelled purchases excluded. See [Reports-and-Exports](Reports-and-Exports.md) |
| [`test_favourites.py`](../backend/tests/test_favourites.py) | Starring and unstarring products, favourites per member, unknown product, pending members refused |
| [`test_ledger.py`](../backend/tests/test_ledger.py) | Slot spins as `game` transactions, history hiding games unless asked, fiscal close resetting balances through adjustment transactions (including deactivated members' debt), every money flow keeping balances reconciled with the ledger, the ledger check finding a tampered balance, admin-only. See [Money-and-Ledger](Money-and-Ledger.md) |
| [`test_member_deletion.py`](../backend/tests/test_member_deletion.py) | Deleting (anonymizing) a deactivated member: writing off balance and fiscal debts, forfeiting credit, separate write-off totals in period stats, no reactivation, deletion preview amounts and blockers, refusals (active, pending, admin, pending items, open undo window), name scrubbing in old records, no messages to deleted members. See [Members-Lifecycle](Members-Lifecycle.md) |
| [`test_message_templates.py`](../backend/tests/test_message_templates.py) | Event message templates: broken templates already stored skip their message without failing the action (single and bulk), literal braces, saving refuses unmatched braces and unknown or unsafe placeholders with a helpful 400, a broken template can still be switched off, the list shows each event's placeholders and flags broken templates |
| [`test_money.py`](../backend/tests/test_money.py) | `to_cents` half-up rounding without float drift, small payments adding up exactly, amounts serialized as JSON numbers, more than two decimals rejected, exact report totals, whole-cent slot payouts |
| [`test_newsletters.py`](../backend/tests/test_newsletters.py) | Newsletter endpoints: admin-only, audience counts (active users only), sending to everyone or admins, HTML sanitizing, delivered / failed counts, log order, empty and over-limit messages, unknown audiences. See [Messaging-and-Newsletters](Messaging-and-Newsletters.md) |
| [`test_profit.py`](../backend/tests/test_profit.py) | Cost prices and profit: profit and margin in reports, missing cost not counted as profit, cost changes not rewriting past profit, cost price admin-only and audited, profit in fiscal summaries |
| [`test_purchase_undo.py`](../backend/tests/test_purchase_undo.py) | The member purchase undo window: charged at once, quantity changes move the balance, cancel reverses and hides, repeat taps merge into the open purchase, new purchase after the window, short grace then refusal, buyer-only changes, positive quantity, price changes not affecting an open purchase, pending purchases when auto-approve is off, cancelled purchases out of reports, `settle` closing early |
| [`test_reports.py`](../backend/tests/test_reports.py) | Purchase report: admin-only (also for inactive admins), window boundaries, default and explicit status filters, charged amount rather than current price, time-zone offsets, empty windows, capped transaction list with uncapped totals, validation of times and statuses, SQL-looking input returned verbatim |
| [`test_rewards.py`](../backend/tests/test_rewards.py) | Recurrence maths (month-end clamping, leap days, next occurrence), the recurring reward scheduler (ledger entries, notify after commit, rollback on failure, idempotency, catching up missed occurrences, only assigned active users, run recording, status `never` / `stale` / failures), API date handling and start dates, manual grants, reactivation skipping missed periods, concurrent balance adjustment. See [Rewards](Rewards.md) and [Scheduled-Jobs](Scheduled-Jobs.md) |
| [`test_telegram_html.py`](../backend/tests/test_telegram_html.py) | `sanitize_telegram_html` and `visible_length`: allowed tags pass, escaping, unknown tags and attributes stripped, unsafe links, unclosed and misnested tags, no formatting inside code, `<br>`, length counted in UTF-16 units like Telegram |
| [`test_users.py`](../backend/tests/test_users.py) | Deactivate All keeping balances, admin-only, `approved_at` set on first approval only, deny for pending registrations only (not deactivated members or users with history), admin user list including open fiscal debt totals; only active members can read the leaderboard and products, while a pending user can still read `/api/me` |
| [`test_utc_timestamps.py`](../backend/tests/test_utc_timestamps.py) | Every `datetime` field in `app.schemas` is UTC-marked, transaction times are sent with a UTC offset, PostgreSQL sessions are configured for UTC |

### Writing a new test

- Put it in the `test_<area>.py` file for the feature, or create a new one; the file needs no registration.
- Prefer going through the API with `client_as(user)` so the test exercises routing, validation, auth dependencies and services together. Build state with `make_user` / `make_product`, and with the API itself when balances must stay consistent.
- Name tests as a sentence describing the behaviour (`test_cancel_reverses_the_charge_and_hides_it`), as the existing files do.
- Small per-file fixtures are normal: `admin`, `people`, `beer`, `menu`, `setup`. Shared helpers are plain module-level functions with a leading underscore (`_buy`, `_report`, `_download`) that also assert the status code: `assert r.status_code == 200, r.text`.
- Use `Decimal("2.50")` for prices and compare money as `Decimal` or as the JSON numbers the API returns.
- After a request, the test session may hold stale objects; call `db.refresh(obj)` or `db.expire_all()` before asserting on database state.
- Check the access rules for new endpoints: a non-admin (and, where relevant, an inactive user) should get a 403.
- Stub anything that would leave the process (Telegram messages) and anything time-dependent with `monkeypatch`, as described above.
- To check money invariants, `ledger.find_mismatches(db)` returns the balances that no longer equal the sum of their transactions (see `_reconciled` in `test_purchase_undo.py`).
- `pytest.mark.parametrize` is used for validation tables (bad statuses, malformed times, unsafe HTML).

### Linting and formatting (ruff)

ruff is configured in [`backend/pyproject.toml`](../backend/pyproject.toml):

| Setting | Value |
|---|---|
| Target | Python 3.12, line length 120 |
| Rules | `E`, `W` (pycodestyle), `F` (pyflakes), `I` (import sorting), `UP` (pyupgrade), `B` (bugbear) |
| Ignored | `E501` (line length is left to the formatter), `E712` (`== True` is the SQLAlchemy filter idiom), `B008` (FastAPI's `Depends(...)` defaults) |
| Per-file | `alembic/versions/*` ignores `E`, `W`, `UP`, `I` (migrations are kept as written) |
| Excluded | `venv` |

```bash
cd backend
uv run ruff check            # lint (CI runs this)
uv run ruff format --check   # formatting (CI runs this)
uv run ruff check --fix && uv run ruff format   # fix most findings locally
```

## Frontend checks

There are no frontend unit, component or end-to-end tests, and no test runner is installed. The safety net is static:

| Check | Command (in `frontend/`) | What it catches |
|---|---|---|
| Type check | `npx tsc -b` | Type errors in `src/` (strict mode, `noUnusedLocals`, `noUnusedParameters`, `noFallthroughCasesInSwitch`, `erasableSyntaxOnly`; see [`tsconfig.app.json`](../frontend/tsconfig.app.json)) and in `vite.config.ts` |
| Lint | `npm run lint` | [`eslint.config.js`](../frontend/eslint.config.js): `@eslint/js` recommended, `typescript-eslint` recommended, `eslint-plugin-react-hooks` recommended (rules of hooks, exhaustive deps) and `eslint-plugin-react-refresh` for Vite; `dist/` is ignored |
| Build | `npm run build` | `tsc -b` then `vite build`; fails on anything that does not bundle |

ESLint warnings do not fail the lint step (there is no `--max-warnings`); at the time of writing it reports two `react-hooks/exhaustive-deps` warnings (in `HomePage.tsx` and `AdminSlotMachinePage.tsx`). Errors do fail it.

Behaviour changes in the frontend are checked by hand: run the app locally (see [Getting-Started](Getting-Started.md)), where `DEV_MODE` logs you in as an admin "Dev User". The app does not let an admin demote themselves, so to see the member view either set the dev user's `is_admin` to false in the local database or test with a non-admin account inside Telegram.

## In CI

The CI workflow ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs on every pull request to `main` and before each release build. The backend job runs `uv sync --locked`, `ruff check`, `ruff format --check` and `pytest`; the frontend job runs `npm ci`, `tsc -b`, `npm run lint` and `npm run build`; a third job runs Trivy. Run the same commands locally before pushing. Details are in [CI-CD-and-Releases](CI-CD-and-Releases.md).
