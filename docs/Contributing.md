# Contributing

`main` is the only long-lived branch and is always releasable. Work happens on short-lived branches merged through pull requests.

## Workflow

1. Branch off an up-to-date `main`: `feat/…`, `fix/…`, `chore/…`, `docs/…`.
2. Make the change, with tests for backend behaviour (see [Testing](Testing.md)), and update `docs/` if the behaviour it describes changed.
3. Run the checks locally:
   ```bash
   cd backend && uv run ruff check --fix && uv run ruff format && uv run pytest
   cd frontend && npx tsc -b && npm run lint && npm run build
   python3 .github/scripts/build_wiki.py --check
   ```
4. Open a PR to `main` with a [conventional](https://www.conventionalcommits.org/) title. CI must pass.
5. Merge with a **merge commit** and delete the branch.

## PR titles

The release notes are built from PR titles, so the title's type decides which section a change lands in and whether the bump type looks right.

| Type | Use for | Release notes section |
|---|---|---|
| `feat:` | New user-visible behaviour | New features |
| `fix:` | Bug fixes | Fixes |
| `perf:` | Performance | Performance |
| `refactor:`, `chore:`, `ci:`, `build:`, `test:`, `docs:`, `style:` | Everything internal | Under the hood |
| `feat!:`, `fix!:` … | Breaking changes, anything that needs action on deploy | Breaking changes |

Write the rest of the title for the people reading the release notes: `feat: let members pin favourite drinks`, not `feat: favourites`.

## Code conventions

### Backend

- **Layers.** Routers stay thin: authorisation through `Depends(require_active_user)` or `Depends(require_admin)`, Pydantic schemas for input and output, and calls into `services/` for business rules. Services are plain functions or classes with static or class methods.
- **New model:** add it in `app/models/`, import it in [`models/__init__.py`](../backend/app/models/__init__.py), and add a numbered Alembic migration (see [Getting Started](Getting-Started.md#database-migrations)).
- **New router:** add it in `app/routers/` and include it in [`main.py`](../backend/app/main.py) with `prefix="/api"`.
- **Money** is `Decimal` everywhere and changes balances through the balance service, so the [ledger check](Money-and-Ledger.md) stays consistent.
- **Times** are UTC.
- **Admin actions** that change data write an [audit log](Audit-Log.md) entry.
- **Member-facing messages** go through message templates where possible, so admins can edit or turn them off. See [Messaging and Newsletters](Messaging-and-Newsletters.md).
- Lint and format with ruff (line length 120). The rules are in [`pyproject.toml`](../backend/pyproject.toml).

### Frontend

- No UI library. New screens use the building blocks in [`src/ui`](../frontend/src/ui/), sizes from `ui/tokens.ts` and colours from the CSS variables in `styles/global.css`, which follow the Telegram theme.
- Show feedback with `useToast()`.
- Call the API through a typed function in `src/api/` built on `apiRequest<T>()`.

See [Frontend](Frontend.md) for details.

## Documentation

This wiki is built from [`docs/`](../docs/) by the Wiki workflow on every push to `main` (see [CI/CD and Releases](CI-CD-and-Releases.md#wiki-publishing)). Change the docs in the same PR as the code they describe.

- One file per page, `Title-With-Hyphens.md`, starting with `# Title` and a one-paragraph summary.
- Add new pages to [`_Sidebar.md`](_Sidebar.md) and the list on [`Home.md`](Home.md).
- Link to other pages as `[text](Page-Name.md)` or `[text](Page-Name.md#anchor)`.
- Link to code relative to `docs/`, e.g. `[main.py](../backend/app/main.py)`. These work when browsing the repo and become GitHub links in the wiki.
- Images go next to the pages in `docs/` and are published with them.
- CI fails on links to missing pages or files.

## Releasing

Maintainers release from `main` with `scripts/release.sh`. See [CI/CD and Releases](CI-CD-and-Releases.md) and [Deployment](Deployment.md).
