# Deployment

Production runs on a single-node k3s cluster managed by Argo CD from a separate `server-config` repository (`manifests/skilta-piikki`). This repository only produces the container images; [`docker-compose.yml`](../docker-compose.yml) is for local development and isn't used in production.

## Images

The [Release workflow](CI-CD-and-Releases.md#releasing) pushes two images to GHCR for each version:

| Image | Contents | Port |
|---|---|---|
| `ghcr.io/jerealeksanteri/skilta-piikki-backend:<version>` | Python 3.12 slim with a locked virtualenv; runs `uvicorn app.main:app` ([`Dockerfile`](../backend/Dockerfile)) | 8000 |
| `ghcr.io/jerealeksanteri/skilta-piikki-frontend:<version>` | nginx serving the built SPA and proxying `/api/` to the backend ([`Dockerfile`](../frontend/Dockerfile), [`nginx.conf`](../frontend/nginx.conf)) | 80 |

Both are also tagged `latest`, but deployments should pin the version.

## Deploying a release

1. Cut the release: `scripts/release.sh patch|minor|major` (see [CI/CD and Releases](CI-CD-and-Releases.md)) and wait for the Release workflow to finish.
2. Read the release notes, especially breaking changes and new migrations.
3. In the `server-config` repo, set the new image tags in `manifests/skilta-piikki/backend/deployment.yaml` and `manifests/skilta-piikki/frontend/deployment.yaml`, then push.
4. Argo CD rolls out the new pods. On startup the backend migrates the database and runs the idempotent seed. Check its logs for migration errors.

Migrations only go forward on startup. To roll back a release that added a migration, run `alembic downgrade <revision>` in the backend container *before* rolling back the image, because older code may not work with the newer schema.

## Runtime requirements

- **One backend replica.** Every backend process runs `alembic upgrade head` and the seed on startup without a lock, so replicas starting together could race. Each process also runs its own scheduler; the jobs guard against running twice, but a single replica keeps this simple. See [Scheduled Jobs](Scheduled-Jobs.md).
- **The backend's service is named `backend`**, port 8000. The frontend's nginx proxies to `backend:8000`.
- **PostgreSQL 17**, reachable through `DATABASE_URL`.
- **Configuration** through environment variables or files in `/run/secrets` (see [Configuration](Configuration.md)). Production needs `BOT_TOKEN` and `DATABASE_URL`, and `DEV_MODE` must be unset or `false`.
- **HTTPS** in front of the frontend: Telegram only opens Mini Apps over HTTPS.

## Caching and stale clients

The frontend's nginx sends `Cache-Control: no-cache` for `index.html` and the SPA fallback, and caches the content-hashed files under `/assets/` for a year. Without this, Telegram's in-app browser kept running the previous release's JavaScript for days after a deploy. Keep these headers if the web server config changes.

## Telegram bot setup

The bot is created with [@BotFather](https://t.me/BotFather). Its token goes in `BOT_TOKEN`, and the production frontend URL is set as the bot's Mini App or menu button URL. The backend only sends messages through the Bot API: it runs no webhook or polling.

## Backups

The database is the only state. Back up the PostgreSQL database with `pg_dump` on a schedule that matches how often fiscal periods are closed. Admins can also export CSVs from the app (see [Reports and Exports](Reports-and-Exports.md)), but those aren't a full backup.
