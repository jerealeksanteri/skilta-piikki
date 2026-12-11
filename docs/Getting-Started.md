# Getting Started

Everything runs locally in Docker Compose with hot reload: PostgreSQL, the backend with uvicorn `--reload`, and the Vite dev server. You don't need Telegram to develop: in dev mode the backend skips login and only logs bot messages.

## Prerequisites

- Docker with Compose v2
- For running tests and lint outside Docker: [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the backend dependencies on first use.
- Optional, for editor tooling in the frontend: Node 22

## Run the app

```bash
cp .env.example .env          # optional: BOT_TOKEN, ADMIN_TELEGRAM_IDS
docker compose up --build
docker compose exec backend python -m app.dev_seed   # optional sample data
```

| What | Where |
|---|---|
| App | http://localhost:5173 |
| API docs (Swagger UI) | http://localhost:8000/docs |
| PostgreSQL | `localhost:5432`, user, password and database all `piikki` |

In the app you are **"Dev User", an admin**: [`docker-compose.yml`](../docker-compose.yml) sets `DEV_MODE=true`, which replaces Telegram login with a fixed dev user and makes the bot log messages instead of sending them. See [Authentication and Roles](Authentication-and-Roles.md).

The Vite dev server proxies `/api` to the backend container (`API_PROXY_TARGET=http://backend:8000`), the same way nginx does in production.

### Sample data

[`app.dev_seed`](../backend/app/dev_seed.py) adds a few members (one still waiting for approval), some purchases, a pending payment request and a monthly recurring reward. It is safe to run again, and it refuses to run unless `DEV_MODE` is on, so it can't touch a real database.

## Everyday tasks

| Task | Command |
|---|---|
| Follow backend logs (including "sent" bot messages) | `docker compose logs -f backend` |
| Open a SQL shell | `docker compose exec db psql -U piikki piikki` |
| Start from an empty database | `docker compose down -v && docker compose up` |
| Run backend tests | `cd backend && uv run pytest` |
| Lint and format the backend | `cd backend && uv run ruff check --fix && uv run ruff format` |
| Type-check, lint and build the frontend | `cd frontend && npx tsc -b && npm run lint && npm run build` |
| Add a backend dependency | `cd backend && uv add <package>` (dev tool: `uv add --dev <package>`) |

Edits under `backend/` and `frontend/` reload automatically. A frontend dependency change needs `docker compose restart frontend`, which re-runs `npm ci` into the container's own `node_modules` volume.

## Database migrations

Migrations live in [`backend/alembic/versions/`](../backend/alembic/versions/), numbered `001_`, `002_`, and so on. The backend applies them on startup, so restarting the backend container is enough to migrate.

To add one, create the next numbered file by hand or with autogenerate, then review it:

```bash
docker compose exec backend alembic revision --autogenerate -m "add something"
# rename to NNN_add_something.py, set revision = "NNN_add_something"
# and down_revision to the previous file's revision, e.g. "015_member_deletion"
```

Keep the numbered naming: each file's `revision` is its file name without `.py`, and `down_revision` is the previous one's. Write a `downgrade()` too; every existing migration has one. The release notes list each release's new migrations, so a clear file name helps. See [Data Model](Data-Model.md#migrations) for the existing ones.

## Trying it inside Telegram

To test the real Mini App flow you need a bot from [@BotFather](https://t.me/BotFather), a public HTTPS URL for the frontend (a tunnel such as cloudflared or ngrok pointed at port 5173), and the backend running with `DEV_MODE=false` and that bot's `BOT_TOKEN`. Set the URL as the bot's Mini App or menu button URL in BotFather. Put your own Telegram ID in `ADMIN_TELEGRAM_IDS` so you start as an admin.

## Next steps

- [Architecture](Architecture.md) for how the pieces fit together
- [Testing](Testing.md) for the test suite
- [Contributing](Contributing.md) before opening a PR
