# Configuration

The backend reads its settings from environment variables through pydantic-settings ([`config.py`](../backend/app/config.py)). The frontend has no runtime configuration: it calls the API on the same origin under `/api`. Some behaviour admins can change from the app is stored in the database instead.

## Backend environment variables

| Variable | Default | Description |
|---|---|---|
| `BOT_TOKEN` | `""` | Telegram bot token. Used to check the signature of Mini App init data and to send bot messages. Required in production: without it nobody can log in. |
| `DATABASE_URL` | `postgresql://piikki:piikki@db:5432/piikki` | SQLAlchemy URL. Sessions are pinned to UTC for PostgreSQL URLs. |
| `ADMIN_TELEGRAM_IDS` | `""` | Comma-separated Telegram user IDs. On every startup each is created as an active admin, or promoted if it already exists. Removing an ID doesn't demote anyone. |
| `AUTO_APPROVE_PURCHASES` | `true` | Purchases count straight away. With `false` they wait in the admin queue like payments do. |
| `UNDO_WINDOW_SECONDS` | `60` | How long a member can change or undo a purchase, and an admin can undo an approve or reject before the member is told. |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins. In production the frontend and API share an origin, so this rarely matters. |
| `DEV_MODE` | `false` | Local development only: skips Telegram login (everyone is "Dev User", an admin), logs bot messages instead of sending them, and allows `app.dev_seed`. **Never enable it in production.** |

### Where values come from

pydantic-settings looks, in order of priority, at:

1. Environment variables
2. A `.env` file in the working directory (the backend container's `/app`)
3. Files in `/run/secrets`, one per variable, named after it (for example `/run/secrets/BOT_TOKEN`), which suits Docker and Kubernetes secrets
4. The defaults above

For local development, copy [`.env.example`](../.env.example) to `.env`. Compose loads it into the backend and sets `DATABASE_URL` and `DEV_MODE` itself.

## Frontend build and dev settings

| Variable | Used by | Description |
|---|---|---|
| `API_PROXY_TARGET` | Vite dev server ([`vite.config.ts`](../frontend/vite.config.ts)) | Where `/api` is proxied in development. Defaults to `http://localhost:8000`; Compose sets `http://backend:8000`. |

In production nginx proxies `/api/` to the upstream `backend:8000` ([`nginx.conf`](../frontend/nginx.conf)), so the backend must be reachable under the host name `backend`.

## Settings stored in the database

Admins change these in the app, without a redeploy:

| Setting | Where | See |
|---|---|---|
| Products, prices, cost prices, order, active flag | `products` table | [Data Model](Data-Model.md) |
| Message templates and whether each is sent | `message_templates` table | [Messaging and Newsletters](Messaging-and-Newsletters.md) |
| Slot machine on/off (`slot_machine_enabled`) | `app_settings` key-value table, which also holds internal state: the last ledger check and the last recurring-reward run | [Slot Machine](Slot-Machine.md), [Data Model](Data-Model.md) |
| Rewards and their schedules | `rewards` table | [Rewards](Rewards.md) |
