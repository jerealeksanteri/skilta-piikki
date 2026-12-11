# Skilta Piikki

Skilta Piikki is a Telegram Mini App that runs a student organisation's drinks tab. Members open it inside Telegram, log what they take from the shared fridge, and see their balance. Admins approve members and payments, manage products, close fiscal periods and send messages through the organisation's Telegram bot.

This wiki is the developer and maintainer documentation. It is built from the [`docs/`](../docs/) folder of the repository and republished on every push to `main`. To change a page, edit the file in `docs/` in a pull request, not here. See [Contributing](Contributing.md#documentation).

## What the app does

| For members | For admins |
|---|---|
| Register by opening the Mini App and wait for approval | Approve, deactivate, promote, delete members |
| Log drinks with a quantity, then change or undo them during a short undo window | Approve or reject payment requests, with their own undo window |
| Pin favourite products | Log payments on behalf of members |
| See balance, rank, the leaderboard and their full history | Manage products, prices and cost prices |
| Request payments, and pay off debts from closed fiscal periods | Close fiscal periods: negative balances become debts and are reset to zero |
| Get Telegram messages on approvals, rejections and rewards | Run rewards (one-off or recurring), the slot machine, newsletters and message templates |
| Play the slot machine, when an admin has turned it on | Read reports, the ledger check and the audit log; export CSVs |

## Where to start

- **New to the code?** Read [Architecture](Architecture.md), then [Getting Started](Getting-Started.md) to run it locally.
- **Working on the backend?** [Data Model](Data-Model.md), [Money and Ledger](Money-and-Ledger.md), [API Reference](API-Reference.md), [Testing](Testing.md).
- **Working on the frontend?** [Frontend](Frontend.md).
- **Shipping a change?** [Contributing](Contributing.md), [CI/CD and Releases](CI-CD-and-Releases.md), [Deployment](Deployment.md).

## All pages

**Overview**
- [Architecture](Architecture.md): components, request flow, repository layout
- [Getting Started](Getting-Started.md): local development with Docker Compose
- [Configuration](Configuration.md): environment variables and runtime settings

**Backend**
- [Data Model](Data-Model.md): tables, relationships, migrations
- [Money and Ledger](Money-and-Ledger.md): balances, purchases, payments, undo windows, fiscal periods, the ledger
- [Reports and Exports](Reports-and-Exports.md): admin reports and CSV exports
- [API Reference](API-Reference.md): every HTTP endpoint
- [Authentication and Roles](Authentication-and-Roles.md): Telegram login, approval, admin rights

**Features**
- [Members Lifecycle](Members-Lifecycle.md): registration to deletion
- [Rewards](Rewards.md): one-off and recurring balance rewards
- [Slot Machine](Slot-Machine.md): the optional game
- [Messaging and Newsletters](Messaging-and-Newsletters.md): bot messages, templates, newsletters
- [Audit Log](Audit-Log.md): who changed what
- [Scheduled Jobs](Scheduled-Jobs.md): background work

**Frontend**
- [Frontend](Frontend.md): pages, API client, UI kit, Telegram integration

**Operations**
- [Testing](Testing.md): backend tests, linting, frontend checks
- [CI/CD and Releases](CI-CD-and-Releases.md): workflows, release process
- [Deployment](Deployment.md): production setup
- [Contributing](Contributing.md): branching, PRs, conventions, docs

## License

[PolyForm Noncommercial License 1.0.0](../LICENSE): free for non-commercial use. Commercial use needs the author's permission.
