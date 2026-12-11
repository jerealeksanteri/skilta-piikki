# Architecture

Skilta Piikki is two deployable pieces and a database: a FastAPI backend that owns all data and business rules, and a React single-page app that Telegram opens as a Mini App. The backend also talks to the Telegram Bot API to send messages, and runs a few background jobs in-process.

## Components

```mermaid
flowchart LR
    subgraph Telegram
        TG[Telegram client]
        BOT[Bot API]
    end
    subgraph Frontend container
        NGINX[nginx<br/>static SPA + /api proxy]
    end
    subgraph Backend container
        API[FastAPI app]
        SCHED[APScheduler jobs]
    end
    DB[(PostgreSQL 17)]

    TG -- opens Mini App --> NGINX
    TG -- "/api/* with Authorization: tma initData" --> NGINX
    NGINX -- proxy /api/ --> API
    API --> DB
    SCHED --> DB
    API -- sendMessage --> BOT
    SCHED -- sendMessage --> BOT
    BOT --> TG
```

| Component | Tech | Where | Role |
|---|---|---|---|
| Frontend | React 19, TypeScript, Vite, react-router | [`frontend/`](../frontend/) | The Mini App UI. Built to static files and served by nginx, which also proxies `/api/` to the backend. See [Frontend](Frontend.md). |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2 | [`backend/`](../backend/) | REST API under `/api`, Telegram auth, business rules, bot messages, background jobs. |
| Database | PostgreSQL 17 | — | All state. Schema managed by Alembic migrations in [`backend/alembic/versions/`](../backend/alembic/versions/). See [Data Model](Data-Model.md). |
| Telegram | Bot API, Mini App (WebApp) | — | Identity (signed init data), the app's host, and the channel for notifications. |

## Request flow

1. A member opens the Mini App from the bot. Telegram loads the frontend and hands it signed **init data** about the user.
2. Every API call sends `Authorization: tma <initDataRaw>`. The backend checks the signature with the bot token (HMAC-SHA256) and that it is under an hour old, then loads or registers the user. See [Authentication and Roles](Authentication-and-Roles.md).
3. Route handlers in [`routers/`](../backend/app/routers/) declare who may call them with `Depends(require_active_user)` or `Depends(require_admin)`, validate input with Pydantic schemas from [`schemas/`](../backend/app/schemas/), and call into [`services/`](../backend/app/services/) for anything beyond simple reads and writes.
4. Services change balances through one place ([`balance.py`](../backend/app/services/balance.py)), record what admins did in the [Audit Log](Audit-Log.md), and send Telegram messages through [`messaging.py`](../backend/app/services/messaging.py).

## Backend startup

On startup ([`main.py`](../backend/app/main.py)) the backend, in order:

1. Runs `alembic upgrade head`, so a new release migrates the database by itself.
2. Runs [`seed.py`](../backend/app/seed.py), which is idempotent: it adds default products and message templates to an empty database, creates or promotes the admins listed in `ADMIN_TELEGRAM_IDS`, and opens the first fiscal period.
3. Starts the in-process scheduler: recurring rewards hourly, a ledger check at 03:00 UTC, and held decision notices every 10 seconds. See [Scheduled Jobs](Scheduled-Jobs.md).

The backend is meant to run as **a single replica**. Every process migrates and seeds on startup without a lock, so two starting at once could race. The jobs themselves are written to tolerate several copies; see [Scheduled Jobs](Scheduled-Jobs.md).

## Conventions worth knowing

- **Money** is `Numeric` in the database and `Decimal` in Python, never floats. See [Money and Ledger](Money-and-Ledger.md).
- **Timestamps** are naive UTC. Database sessions are pinned to `timezone=UTC` ([`database.py`](../backend/app/database.py)) so PostgreSQL doesn't shift aware values into the server's time zone.
- **Constraint names** follow a fixed naming convention set on the SQLAlchemy metadata, so Alembic migrations get stable names.
- **Undo windows**: members can change or undo a purchase, and admins can undo an approve or reject, for `UNDO_WINDOW_SECONDS` (60 s by default). The member is only messaged once the admin's decision is final.
- **Soft deletes**: products and members are deactivated rather than removed; member deletion is a separate, explicit step. See [Members Lifecycle](Members-Lifecycle.md).
- **Feature toggles and job state** live in the `app_settings` key-value table: whether the slot machine is on, the last ledger check, and the last recurring-reward run.

## Repository layout

```
backend/
  app/
    auth/        Telegram init-data validation and the auth dependencies
    models/      SQLAlchemy models (registered in models/__init__.py)
    routers/     FastAPI routers, all mounted under /api in main.py
    schemas/     Pydantic request and response models
    services/    Business logic: balances, purchases, decisions, ledger, rewards,
                 fiscal stats, reports, exports, messaging, scheduler, ...
    config.py    Settings (pydantic-settings)
    database.py  Engine, session factory, declarative Base
    main.py      App, CORS, routers, startup (migrate, seed, scheduler)
    seed.py      Idempotent startup seed
    dev_seed.py  Sample data for local development (DEV_MODE only)
  alembic/       Migrations, numbered 001_, 002_, ...
  tests/         pytest suite
frontend/
  src/
    api/         Typed API client, one module per area
    components/  Feature components
    pages/       Route pages (member and admin)
    ui/          Shared building blocks and design tokens
    context/     UserContext
    utils/       Helpers
  nginx.conf     Production web server config
docs/            This documentation, published to the wiki
scripts/         release.sh
.github/         CI, Release and Wiki workflows and their scripts
docker-compose.yml  Local development stack
```
