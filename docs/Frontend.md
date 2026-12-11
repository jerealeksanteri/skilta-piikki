# Frontend

The frontend is a single-page React 19 + TypeScript app built with Vite, opened inside Telegram as a Mini App. It has no UI library and no CSS framework: components are styled with inline `style` objects that read colours from CSS variables, which in turn come from the Telegram theme. All data goes through one small `fetch` wrapper that adds the Telegram `tma` auth header. In production the built files are served by nginx, which also proxies `/api/` to the backend.

This page walks through the code in [`frontend/src`](../frontend/src) from entry point to build, and ends with a short how-to for adding a screen.

## Directory layout

| Path | What lives there |
|---|---|
| [`main.tsx`](../frontend/src/main.tsx) | Entry point: Telegram setup, mounts `<App />` |
| [`App.tsx`](../frontend/src/App.tsx) | Loads the current user, gates pending users, declares all routes |
| [`api/`](../frontend/src/api) | `apiRequest<T>()` in `client.ts` plus one module per backend area |
| [`components/`](../frontend/src/components) | Feature components shared by pages (layout, product grid, undo rows, dialogs) |
| [`context/UserContext.ts`](../frontend/src/context/UserContext.ts) | The current user and `refreshUser()` |
| [`pages/`](../frontend/src/pages) | One component per route |
| [`styles/global.css`](../frontend/src/styles/global.css) | The only stylesheet: theme variables, resets, date-input fixes, undo animations |
| [`types/index.ts`](../frontend/src/types/index.ts) | Shared TypeScript types mirroring the backend's response schemas |
| [`ui/`](../frontend/src/ui) | The small in-house UI kit: buttons, cards, fields, tabs, toast, tokens |
| [`utils/`](../frontend/src/utils) | Pure helpers: dates, undo windows, navigation guard, newsletter markup, confirm texts |
| [`telegram.d.ts`](../frontend/src/telegram.d.ts) | Types for the part of `window.Telegram.WebApp` the app uses |

## Startup

```mermaid
sequenceDiagram
    participant TG as Telegram client
    participant Main as main.tsx
    participant App as App.tsx
    participant API as /api/me

    TG->>Main: loads index.html (+ telegram-web-app.js)
    Main->>Main: tg.ready(), tg.expand()
    Main->>Main: setInitData(tg.initData)
    Main->>App: render <App /> in StrictMode
    App->>API: getMe() with "Authorization: tma <initData>"
    alt request fails
        App-->>TG: full-screen error text
    else user.is_active == false
        App-->>TG: PendingApprovalPage (no router, no nav)
    else active user
        App-->>TG: UserContext + ToastProvider + BrowserRouter + Layout + Routes
    end
```

[`index.html`](../frontend/index.html) loads Telegram's `telegram-web-app.js` from `telegram.org` with a plain `<script>` tag before the app bundle, so `window.Telegram.WebApp` exists by the time [`main.tsx`](../frontend/src/main.tsx) runs. `main.tsx` calls `ready()` (hides Telegram's loading placeholder) and `expand()` (opens the Mini App at full height), and hands the raw init data string to the API client with `setInitData()`. Outside Telegram `initData` is empty, so no auth header is sent; this only works against a backend running with `DEV_MODE=true` (see [Getting-Started](Getting-Started.md) and [Authentication-and-Roles](Authentication-and-Roles.md)).

[`App.tsx`](../frontend/src/App.tsx) then calls `GET /api/me` once:

- While it is in flight, a centred "Loading..." is shown.
- If it fails, the error message (e.g. `Missing or invalid Authorization header`, `Init data expired`) is shown full-screen in the destructive colour. There is no retry; the user reopens the Mini App.
- If the user exists but `is_active` is false, `PendingApprovalPage` is rendered on its own, outside the router and the layout. The backend auto-creates unknown Telegram users as inactive on their first request to `/me`, so a brand-new user lands here until an admin approves them. Deactivated members also have `is_active = false` and see the same screen.
- Otherwise the app renders the providers and the router.

## Routing and pages

Routing uses `react-router-dom` v7 with `<BrowserRouter>` (real paths, not hash URLs; nginx falls back to `index.html` for unknown paths). All routes are declared flat in `App.tsx` and wrapped in the same `Layout`. There is no route-level access control: every route is registered for every active user, and each admin page checks `user?.is_admin` itself and renders `Admin access required.` otherwise. The real enforcement is the backend's `require_admin` dependency; the client-side check only avoids showing a broken page.

| Route | Page | Who sees it | What it does |
|---|---|---|---|
| *(any, before routing)* | [`PendingApprovalPage`](../frontend/src/pages/PendingApprovalPage.tsx) | Users with `is_active = false` | Static "Access Pending" message |
| `/` | [`HomePage`](../frontend/src/pages/HomePage.tsx) | Active members | Balance, fiscal debt total and rank; purchases still in their undo window (change quantity, cancel, settle); open fiscal debts with "request payment"; buttons to Log Payment and Slot Machine; floating `+` button that opens the product overlay (favourites first) |
| `/history` | [`HistoryPage`](../frontend/src/pages/HistoryPage.tsx) | Active members | The member's own transactions, with a toggle to include slot machine spins |
| `/ranking` | [`LeaderboardPage`](../frontend/src/pages/LeaderboardPage.tsx) | Active members | Balance ranking with medals, a "Blacklist" section for balances at or below -50 €, current user highlighted |
| `/payment` | [`PaymentRequestPage`](../frontend/src/pages/PaymentRequestPage.tsx) | Active members | Request a payment (amount + note) for an admin to approve; navigates to history afterwards |
| `/slot-machine` | [`SlotMachinePage`](../frontend/src/pages/SlotMachinePage.tsx) | Active members | 1 € spin with a 2-second client-side reel animation, result and personal stats; disabled when the admin toggle is off. See [Slot-Machine](Slot-Machine.md) |
| `/admin` | [`AdminPage`](../frontend/src/pages/AdminPage.tsx) | Admins | Hub: links to all admin pages, ledger check status, pending transactions with approve / reject, decisions still in their undo window, list of all users and balances |
| `/admin/payment` | [`AdminPaymentPage`](../frontend/src/pages/AdminPaymentPage.tsx) | Admins | Log a cash payment on behalf of a member |
| `/admin/users` | [`AdminUsersPage`](../frontend/src/pages/AdminUsersPage.tsx) | Admins | Add a user by Telegram ID; promote / demote / deactivate active users; Deactivate All; approve or deny pending registrations; reactivate or permanently delete (anonymize) deactivated members. See [Members-Lifecycle](Members-Lifecycle.md) |
| `/admin/products` | [`AdminProductsPage`](../frontend/src/pages/AdminProductsPage.tsx) | Admins | Add and edit products (name, price, emoji, optional cost price); "Delete" deactivates; reactivate inactive products |
| `/admin/fiscal` | [`AdminFiscalPage`](../frontend/src/pages/AdminFiscalPage.tsx) | Admins | Current period, close period, pending debt payments (approve / reject), closed periods with stats and debts (mark paid), CSV export. See [Money-and-Ledger](Money-and-Ledger.md) |
| `/admin/reports` | [`AdminReportsPage`](../frontend/src/pages/AdminReportsPage.tsx) | Admins | Purchase report for a time window (presets such as "Since yesterday 18:00", status filter): profit, by product, by user, transactions, CSV export. See [Reports-and-Exports](Reports-and-Exports.md) |
| `/admin/newsletter` | [`AdminNewsletterPage`](../frontend/src/pages/AdminNewsletterPage.tsx) | Admins | Compose a newsletter with lightweight markup, live Telegram-style preview, audience choice, send confirmation, sent log; draft kept in `localStorage`. See [Messaging-and-Newsletters](Messaging-and-Newsletters.md) |
| `/admin/messages` | [`AdminMessagesPage`](../frontend/src/pages/AdminMessagesPage.tsx) | Admins | Edit bot message templates and switch each event message on or off |
| `/admin/rewards` | [`AdminRewardsPage`](../frontend/src/pages/AdminRewardsPage.tsx) | Admins | Tabs for one-time rewards, recurring rewards (with start date) and grant history; scheduler status. See [Rewards](Rewards.md) |
| `/admin/slot-machine` | [`AdminSlotMachinePage`](../frontend/src/pages/AdminSlotMachinePage.tsx) | Admins | Enable / disable the game, statistics for the current fiscal period or all time, top winners |
| `/admin/audit-log` | [`AdminAuditLogPage`](../frontend/src/pages/AdminAuditLogPage.tsx) | Admins | Admin action log with filters by admin and by action (grouped by category) and "Load more" paging. See [Audit-Log](Audit-Log.md) |

There is no catch-all route: an unknown path renders the layout with an empty content area.

### Shared feature components

These live in [`components/`](../frontend/src/components) and are composed by pages; they are not part of the generic UI kit.

| Component | Used by | Purpose |
|---|---|---|
| `Layout` | `App` | Page wrapper and the fixed bottom tab bar (below) |
| `BalanceDisplay` | Home | Big balance, fiscal debt total and rank |
| `ProductOverlay`, `ProductGrid`, `ProductCard` | Home | Full-screen product picker with quantity, favourites section and star toggle |
| `PendingPurchases` | Home | Purchases in their undo window: `−` / `+` change the quantity (`−` at 1 cancels), `✓` settles early |
| `RecentDecisions` | Admin | Approvals and rejections any admin made in the last minute, with Undo, and `✓` to finish early (the member is notified when the window ends or at once on `✓`) |
| `UndoRow` | `PendingPurchases`, `RecentDecisions` | One row with a draining progress bar and slide-out when the window closes |
| `FiscalDebtsList` | Home | The member's open fiscal debts with "mark as paid" (asks with `window.confirm`) |
| `LedgerStatus` | Admin | Result of the nightly ledger check, with a button to re-run it |
| `ExportButtons` | Reports, Fiscal | CSV download buttons plus the format chip (Excel FI / standard), remembered in `localStorage` |
| `ConfirmDialog` | Newsletter | Modal with emoji, title, subtitle and confirm / cancel; supports a loading and a destructive state |
| `TransactionList`, `TransactionItem` | History | Transaction rows with type, status and amount |

## Layout and bottom navigation

[`Layout.tsx`](../frontend/src/components/Layout.tsx) renders the page content above a fixed bottom `<nav>` with up to four tabs:

| Tab | Path | Visible to |
|---|---|---|
| 🏠 Home | `/` | everyone |
| 📋 History | `/history` | everyone |
| 🏆 Ranking | `/ranking` | everyone |
| ⚙️ Admin | `/admin` | `user.is_admin` only |

A tab is active when the path matches exactly (Home) or starts with the tab path (so every `/admin/...` page highlights Admin). The nav respects `env(safe-area-inset-bottom)` and has a small copyright footer. The content area has `paddingBottom: 110px` so nothing hides behind the bar; anything else fixed to the bottom (the toast, the Home `+` button) uses `tokens.aboveNav` (`104px`).

Tab clicks go through `guardedNavigate()` from the [navigation guard](#utilities), so a page with unsaved work can intercept them. Sub-pages have no tab of their own; they use the kit's `BackButton` (defaults to "← Back to Admin" → `/admin`). Telegram's native back button is not used.

## Current user: `UserContext`

[`context/UserContext.ts`](../frontend/src/context/UserContext.ts) exposes `{ user, refreshUser }` through `useUser()`. The provider lives in `App.tsx`, which owns the state. The context is in its own file (not `App.tsx`) because a module that exports both components and non-components breaks React fast refresh.

- `user` is the `User` from `GET /api/me`: identity, `is_admin`, `is_active`, `balance` (current period), `fiscal_debt_total` (open debts from closed periods), `total_balance`, `approved_at`. Note that `/me` currently sets `total_balance` to the same value as `balance` (debts are not subtracted); Home shows it as the balance and lists the fiscal debt total separately as "Plus X € owed from previous periods".
- `refreshUser()` re-fetches `/me`. Pages call it after anything that moves the member's money (purchase, quantity change, cancel, spin) so the balance on screen stays right.
- If `refreshUser()` fails, it sets the same top-level error state as the initial load, which replaces the whole app with the error screen.

The approval state is not polled. A pending user who gets approved sees the app on the next open (or reload).

## API client layer

All HTTP goes through [`api/client.ts`](../frontend/src/api/client.ts):

```ts
export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T>
```

- Prefixes `path` with `/api`, so modules write `/transactions/mine`, not `/api/transactions/mine`. Requests are same-origin: the Vite dev server or nginx proxies `/api` to the backend.
- Always sends `Content-Type: application/json`, merged with any `options.headers`. Callers pass `body: JSON.stringify(...)` themselves.
- Adds `Authorization: tma <initDataRaw>` when `setInitData()` has been called (that is, inside Telegram). The backend validates the HMAC and the 1-hour `auth_date` expiry; see [Authentication-and-Roles](Authentication-and-Roles.md).
- On a non-2xx response, it tries to parse the JSON body and throws `new Error(body.detail || "API error: <status>")`. FastAPI's `HTTPException` detail strings therefore reach the UI as `e.message`, and pages typically show them in a toast. (A 422 validation error has a list as `detail`, which turns into an unhelpful message.)
- On success it always returns `response.json()`; every endpoint the app uses returns JSON.

There is no retry, caching, request cancellation or global error handler. Pages call API functions in `useEffect` and handle errors locally, usually with `console.error` for background loads and a toast for user actions.

The per-area modules are thin typed wrappers, one function per endpoint:

| Module | Covers |
|---|---|
| [`users.ts`](../frontend/src/api/users.ts) | `/me`, leaderboard, user list, create, activate / deactivate / deactivate-all, promote / demote, deny, deletion preview, delete |
| [`transactions.ts`](../frontend/src/api/transactions.ts) | Purchases (create, undoable list, quantity, cancel, settle), payments and payment requests, own history, pending list, approve / reject, recently decided, undo / finish decision |
| [`products.ts`](../frontend/src/api/products.ts) | Active products, all products (admin), create, update, delete (deactivate) |
| [`favourites.ts`](../frontend/src/api/favourites.ts) | Get, add, remove favourite products; each returns the new list of product IDs |
| [`fiscal.ts`](../frontend/src/api/fiscal.ts) | Fiscal periods, close period, period stats and debts, own debts, debt payment request / approve / reject / mark paid, pending debts |
| [`reports.ts`](../frontend/src/api/reports.ts) | Purchase report for a window and statuses |
| [`exports.ts`](../frontend/src/api/exports.ts) | CSV exports via a signed link (below) |
| [`ledger.ts`](../frontend/src/api/ledger.ts) | Read and re-run the ledger check |
| [`messages.ts`](../frontend/src/api/messages.ts) | List and update message templates |
| [`newsletters.ts`](../frontend/src/api/newsletters.ts) | Audience counts, sent log, send |
| [`rewards.ts`](../frontend/src/api/rewards.ts) | Rewards CRUD, manual grant, grant history, scheduler status |
| [`slot-machine.ts`](../frontend/src/api/slot-machine.ts) | Spin, history, own stats, status, admin stats, toggle |
| [`audit.ts`](../frontend/src/api/audit.ts) | Audit log page (`actorId`, `action`, `beforeId` paging) and filter options |

Most response types live in [`types/index.ts`](../frontend/src/types/index.ts); `slot-machine.ts`, `audit.ts` (its query type), `rewards.ts` (input types) and `exports.ts` declare their own request/response interfaces next to the functions. For the endpoints themselves see [API-Reference](API-Reference.md).

### CSV downloads

`downloadCsv()` in [`exports.ts`](../frontend/src/api/exports.ts) cannot simply fetch the file: Telegram's in-app download cannot send the `tma` header. Instead it `POST`s the export request to `/admin/exports`, gets back a short-lived signed URL and a file name, and then:

- inside Telegram with Bot API 8.0+ (`tg.downloadFile` exists and `isVersionAtLeast('8.0')`), calls `tg.downloadFile({ url, file_name })`, which shows Telegram's own save sheet;
- otherwise, creates a temporary `<a download>` and clicks it.

See [Reports-and-Exports](Reports-and-Exports.md) for the backend side.

## Telegram WebApp integration

The integration is deliberately small. What is used:

| Feature | Where | Notes |
|---|---|---|
| `telegram-web-app.js` | [`index.html`](../frontend/index.html) | Loaded from `telegram.org`; defines `window.Telegram.WebApp` and keeps the `--tg-theme-*` CSS variables up to date |
| `ready()`, `expand()` | [`main.tsx`](../frontend/src/main.tsx) | Called once at startup |
| `initData` | `main.tsx` → `client.ts` | Raw signed string sent as the `tma` auth header |
| Theme colours | [`global.css`](../frontend/src/styles/global.css) | Read only through CSS variables, never through `themeParams` in JS; theme changes apply without any app code |
| `downloadFile()`, `isVersionAtLeast()` | [`exports.ts`](../frontend/src/api/exports.ts) | CSV downloads (Bot API 8.0+) |

Not used: Telegram's `BackButton`, `MainButton`, `HapticFeedback`, `showPopup` / `showConfirm` (the app uses `window.confirm` or `ConfirmDialog`), `CloudStorage` (`localStorage` is used for the two small preferences), and `initDataUnsafe` (the user's identity always comes from the backend). [`telegram.d.ts`](../frontend/src/telegram.d.ts) declares only this subset as a global `Window` augmentation; extend it when you use another WebApp method.

## UI kit (`src/ui/`)

Everything is exported from [`ui/index.ts`](../frontend/src/ui/index.ts); import from `'../ui'`, not from the individual files.

| Export | File | What it is |
|---|---|---|
| `Button` | [`Button.tsx`](../frontend/src/ui/Button.tsx) | `variant` `primary` (filled) or `secondary` (grey with coloured text); `tone` `default` / `destructive` / `positive`; `size` `xs` (crowded rows), `sm` (row actions), `md` (forms, default), `lg` (full-width calls to action); `block` for full width. Defaults to `type="button"`; dims when `disabled` |
| `Card`, `Divider` | [`Card.tsx`](../frontend/src/ui/Card.tsx) | White rounded surface on the grey page (`padded` adds inner padding); hairline between list rows, inset 16px like iOS lists |
| `Chip`, `Badge` | [`Chip.tsx`](../frontend/src/ui/Chip.tsx) | Small toggle button with `selected` (sets `aria-pressed`) for presets and filters; small label such as "Admin" (`accent` or `muted`) |
| `EmptyState`, `Loading` | [`EmptyState.tsx`](../frontend/src/ui/EmptyState.tsx) | Centred grey message; `Loading` is an `EmptyState` saying "Loading..." with more padding |
| `TextField`, `Select`, `DateTimeField` | [`fields.tsx`](../frontend/src/ui/fields.tsx) | Inputs with optional `label` and `hint`; `size="sm"` for inline rows. Use `DateTimeField` (`date`, `time` or `datetime-local`) rather than a bare `<input type="date">` so it fits its container on iOS |
| `Section`, `SectionHeader` | [`Section.tsx`](../frontend/src/ui/Section.tsx) | Page block with 16px side padding and an optional uppercase title; header `tone` `default` / `destructive` / `warning` |
| `Tabs` | [`Tabs.tsx`](../frontend/src/ui/Tabs.tsx) | Generic, typed underlined tabs for views within one page (`TabItem<T>`) |
| `BackButton` | [`BackButton.tsx`](../frontend/src/ui/BackButton.tsx) | Link-coloured "← Back to Admin"; `to`, custom label, `flush` (no side padding), `onClick` override (e.g. to ask before leaving) |
| `ToastProvider`, `useToast` | [`Toast.tsx`](../frontend/src/ui/Toast.tsx), [`toastContext.ts`](../frontend/src/ui/toastContext.ts) | The toast system (below) |
| `tokens` | [`tokens.ts`](../frontend/src/ui/tokens.ts) | Design tokens (below) |

### Tokens

[`tokens.ts`](../frontend/src/ui/tokens.ts) holds sizes only; colours stay in CSS variables so they follow the Telegram theme.

| Token | Values |
|---|---|
| `space` | `xs` 4, `sm` 8, `md` 12, `lg` 16, `xl` 24, `xxl` 32 (px) |
| `radius` | `xs` 6, `sm` 8, `md` 10, `lg` 12, `chip` 14, `pill` 20 (px) |
| `fontSize` | `xs` 11, `sm` 12, `md` 13, `base` 14, `lg` 15 (px) |
| `zIndex` | `nav` 100, `overlay` 200, `toast` 300 |
| `aboveNav` | `104px`: bottom offset that clears the tab bar |

### Toasts

`ToastProvider` (mounted once in `App.tsx`, inside `UserContext` and outside the router) owns a single message. `useToast()` returns `show(message, durationMs = 2500)`:

```tsx
const showToast = useToast();
showToast('Payment request sent!');
showToast(e instanceof Error ? e.message : 'Failed', 3000);
```

A new toast replaces the current one and restarts the timer. The toast is a pill centred `aboveNav` from the bottom, in inverted colours (`--text` background, `--bg` text), with `role="status"` and `aria-live="polite"`. By convention errors use 3000 ms and confirmations the default or 2000 ms.

The context object is in `toastContext.ts`, separate from the provider component, for the same fast-refresh reason as `UserContext`.

## Styling conventions

- **No UI library, no CSS modules, no Tailwind.** Components use inline `style` props. Larger pages define a `const styles = { ... }` object at the top of the file; string literal types need `as const` (`position: 'fixed' as const`).
- **Colours only through CSS variables.** [`global.css`](../frontend/src/styles/global.css) maps the Telegram theme onto short names with light-theme fallbacks for use outside Telegram:

  | Variable | Telegram source | Fallback |
  |---|---|---|
  | `--bg` | `--tg-theme-bg-color` | `#ffffff` |
  | `--text` | `--tg-theme-text-color` | `#000000` |
  | `--hint` | `--tg-theme-hint-color` | `#999999` |
  | `--link` | `--tg-theme-link-color` | `#2678b6` |
  | `--btn` | `--tg-theme-button-color` | `#3390ec` |
  | `--btn-text` | `--tg-theme-button-text-color` | `#ffffff` |
  | `--secondary-bg` | `--tg-theme-secondary-bg-color` | `#f0f0f0` |
  | `--destructive` | `--tg-theme-destructive-text-color` | `#e53935` |
  | `--section-bg` | `--tg-theme-section-bg-color` | `#ffffff` |
  | `--section-header` | `--tg-theme-section-header-text-color` | `#3390ec` |
  | `--subtitle` | `--tg-theme-subtitle-text-color` | `#999999` |
  | `--positive` | *(none)* | `#4caf50` |
  | `--warning` | *(none)* | `#ff9800` |

  The page background is `--secondary-bg`; cards are `--bg`. Money uses `--destructive` for negative and `--positive` for positive amounts. A few hard-coded colours remain (for example the purple Slot Machine button on Home and `#fff` text on filled destructive/positive buttons).
- **Sizes from `tokens`** in new code rather than raw pixel strings (older pages still have many literals).
- **Global CSS is the exception**, used only for what inline styles cannot express: resets, the iOS date/time input fix, and the `undo-drain` / `undo-leave` keyframes with a `prefers-reduced-motion` rule for the undo rows.
- **Emoji as icons**: tabs, admin links and products use emoji; there is no icon set.
- **English UI text, Finnish date formats** (see `date.ts`).

## Utilities

| Module | What it does |
|---|---|
| [`date.ts`](../frontend/src/utils/date.ts) | All date formatting, in the `fi-FI` locale: `formatDateTime` (`9.11.2026 klo 14.05`), `formatShortDateTime`, `formatDate` (`9. marrask. 2026`), `formatDayTime`; plus `toInputValue` / `fromInputValue` to convert between `Date` and a `datetime-local` input value in local time. The backend sends UTC timestamps marked with `Z`, so `new Date(...)` gives the right local time |
| [`undoWindow.ts`](../frontend/src/utils/undoWindow.ts) | `toUndoItems()` turns transactions into `{ tx, deadline }` rows. The server sends time *remaining* (`undo_remaining_ms` for purchases, `decision_remaining_ms` for admin decisions) instead of a deadline, so a phone with a wrong clock still counts correctly. On a re-sync, a row whose new deadline is within 1.5 s of the old one keeps the old deadline so its progress bar doesn't restart. Home and Admin re-sync on mount and whenever the page becomes visible again (`visibilitychange`), because timers pause in the background |
| [`navigationGuard.ts`](../frontend/src/utils/navigationGuard.ts) | A minimal replacement for `useBlocker`, which `<BrowserRouter>` doesn't support. A page registers one guard with `setNavigationGuard()` (the returned function unregisters it, so it can be returned from `useEffect`). `guardedNavigate(proceed)` asks the guard first; a guard returns `true` if it took over (e.g. opened a "Discard?" dialog) and calls `proceed` itself later. Only the bottom tab bar goes through it; the newsletter page is the only user |
| [`telegramMarkup.ts`](../frontend/src/utils/telegramMarkup.ts) | Converts the newsletter editor's markers (`**bold**`, `__italic__`, `++underline++`, `~~strike~~`, `\|\|spoiler\|\|`, `` `code` ``, `[text](https://...)`, `> ` quotes) to Telegram Bot API HTML. Escapes all user text first; code spans and links are protected from the other markers. The same HTML is used for the preview and sent to the server (which sanitizes it again). `visibleLength()` counts characters as Telegram does, against `TELEGRAM_MESSAGE_LIMIT` (4096) |
| [`deactivationWarnings.ts`](../frontend/src/utils/deactivationWarnings.ts) | Confirm texts for deactivating one member (`null` when nothing is owed either way, so no confirm is shown) and for Deactivate All (counts and sums of debt, fiscal debt and credit among the affected non-admins) |
| [`memberDeletion.ts`](../frontend/src/utils/memberDeletion.ts) | Confirm text for permanently deleting a deactivated member, built from the backend's deletion preview: what is written off or forfeited, and that history stays as "Deleted member #id" |

## Types

[`types/index.ts`](../frontend/src/types/index.ts) mirrors the backend's Pydantic response schemas by hand; nothing is generated. Money arrives as JSON numbers in euros (the backend serializes its `Decimal`s as numbers), and timestamps as ISO strings. Optional fields marked `?` are only present on some endpoints (for example `Product.cost_price` is admin-only, `Transaction.undo_remaining_ms` is purchases-only). When a backend schema changes, update the matching interface here; `tsc` only catches mismatches between frontend files, not against the API.

## Local development and the Vite proxy

[`vite.config.ts`](../frontend/vite.config.ts) runs the dev server on port 5173 and proxies `/api` to `process.env.API_PROXY_TARGET`, defaulting to `http://localhost:8000`. In [`docker-compose.yml`](../docker-compose.yml) the `frontend` service sets `API_PROXY_TARGET=http://backend:8000` and runs `npm ci && npm run dev -- --host 0.0.0.0` with the source mounted, so edits hot-reload. Running `npm run dev` on the host against a backend on `localhost:8000` needs no variable. See [Getting-Started](Getting-Started.md).

| Script | Command | Use |
|---|---|---|
| `npm run dev` | `vite` | Dev server with HMR |
| `npm run build` | `tsc -b && vite build` | Type-check, then build to `dist/` |
| `npm run lint` | `eslint .` | Lint (see [Testing](Testing.md#frontend-checks)) |
| `npm run preview` | `vite preview` | Serve the built `dist/` locally (no `/api` proxy) |

## Production build and nginx

[`frontend/Dockerfile`](../frontend/Dockerfile) is a two-stage build: `node:22-alpine` runs `npm ci` and `npm run build`; the result in `dist/` is copied into `nginx:alpine` with [`nginx.conf`](../frontend/nginx.conf) replacing the default site. The container listens on port 80.

nginx has three locations:

| Location | Behaviour | `Cache-Control` |
|---|---|---|
| `/api/` | Proxied to the `backend` upstream on port 8000 (the host name `backend` must resolve to the backend service), with `Host`, `X-Real-IP` and `X-Forwarded-For` set | from the backend |
| `/assets/` | Static files only; a missing file is a real 404 | `public, max-age=31536000, immutable` |
| `/` | Static files, falling back to `index.html` for client-side routes | `no-cache` |

**Why the split.** Vite puts a content hash in every JS and CSS file name under `/assets/`, so a release produces new names and old files can be cached forever. `index.html` has a fixed name and points to the current hashed files; it must be revalidated on every open. Without an explicit header, browsers and Telegram's in-app browser cache it heuristically (roughly 10% of its age, i.e. days) and keep running the previous release's JavaScript after a deploy. `no-cache` still allows caching but forces a conditional request, so a new deploy is picked up on the next open. The `=404` on `/assets/` stops a stale `index.html` from requesting an old hashed file and getting `index.html` back as JavaScript.

Deployment of the image is covered in [Deployment](Deployment.md) and [CI-CD-and-Releases](CI-CD-and-Releases.md).

## Adding a new screen

1. **Types.** Add the response interfaces to [`types/index.ts`](../frontend/src/types/index.ts), matching the backend schema field for field.
2. **API functions.** Add typed wrappers to the matching module in [`api/`](../frontend/src/api), or a new `api/<area>.ts`:
   ```ts
   import { apiRequest } from './client';
   import type { Thing } from '../types';

   export function listThings(): Promise<Thing[]> {
     return apiRequest<Thing[]>('/things');
   }

   export function createThing(data: { name: string }): Promise<Thing> {
     return apiRequest<Thing>('/things', { method: 'POST', body: JSON.stringify(data) });
   }
   ```
3. **Page.** Create `pages/<Name>Page.tsx` with a default-exported component. Follow the existing shape:
   - `const { user, refreshUser } = useUser();` and, for an admin page, `if (!user?.is_admin) return <EmptyState>Admin access required.</EmptyState>;` (after all hooks).
   - Load data in `useEffect`, keep a `loading` flag and render `<Loading />` meanwhile.
   - Build the page from `Section`, `Card`, `Divider`, `Button`, the fields and `EmptyState` from `'../ui'`; use `tokens` for sizes and CSS variables for colours.
   - Report results and errors with `useToast()`: `showToast(e instanceof Error ? e.message : 'Failed', 3000)`.
   - Call `refreshUser()` after anything that changes the member's balance.
   - On admin sub-pages, put a `<BackButton />` at the top.
   - Format dates with `utils/date.ts`, never with ad-hoc `toLocaleString` calls.
4. **Route.** Import the page in [`App.tsx`](../frontend/src/App.tsx) and add a `<Route>`. Admin pages go under `/admin/...`.
5. **Entry point.** For an admin page, add `{ to: '/admin/<name>', label: '<emoji> <Label>' }` to `ADMIN_LINKS` in [`AdminPage.tsx`](../frontend/src/pages/AdminPage.tsx). For a new top-level tab, add it to `TABS` in [`Layout.tsx`](../frontend/src/components/Layout.tsx) (keep the bar to four or five tabs).
6. **Unsaved work.** If leaving the page could lose input, register a guard with `setNavigationGuard()` and route your own back button through the same confirm.
7. **Check.** Run `npx tsc -b`, `npm run lint` and `npm run build` before opening the PR; CI runs the same (see [Testing](Testing.md)). Remember the backend must enforce access itself with `require_active_user` / `require_admin`.
