# Reports and Exports

Admins get two kinds of read-only accounting output: the **purchase report**, a JSON endpoint behind the admin Reports page that totals purchases in a time window by product and by member (with cost and profit), and **CSV exports** of that report and of the fiscal periods, downloaded through short-lived signed links in either a Finnish-Excel or a standard CSV format. Both only read data. The figures come from the ledger described in [Money and Ledger](Money-and-Ledger.md).

| Piece | Code |
|---|---|
| Purchase report query | [services/reports.py](../backend/app/services/reports.py) |
| Purchase report endpoint | [routers/reports.py](../backend/app/routers/reports.py), [schemas/report.py](../backend/app/schemas/report.py) |
| CSV building and link signing | [services/exports.py](../backend/app/services/exports.py) |
| Export endpoints | [routers/exports.py](../backend/app/routers/exports.py) |
| Fiscal period figures (shared with exports) | [services/fiscal_stats.py](../backend/app/services/fiscal_stats.py) |
| Frontend | [AdminReportsPage.tsx](../frontend/src/pages/AdminReportsPage.tsx), [AdminFiscalPage.tsx](../frontend/src/pages/AdminFiscalPage.tsx), [ExportButtons.tsx](../frontend/src/components/ExportButtons.tsx), [api/exports.ts](../frontend/src/api/exports.ts) |
| Tests | [test_reports.py](../backend/tests/test_reports.py), [test_exports.py](../backend/tests/test_exports.py), [test_profit.py](../backend/tests/test_profit.py) |

## Purchase report

`GET /api/admin/reports/purchases` (admin only; an inactive admin also gets 403).

| Query parameter | Required | Notes |
|---|---|---|
| `start` | yes | ISO 8601 date-time. With an offset it is converted to UTC; without one it is taken as UTC. |
| `end` | yes | Same format. Must be after `start`, else **400**. |
| `status` | no, repeatable | Any of `pending`, `approved`, `rejected`. Default `approved` + `pending`. Anything else (including `cancelled`) is a **422**. |

The window is half-open, `start <= created_at < end`, and only `type = 'purchase'` rows with one of the chosen statuses count. A malformed time is a 422. Every value is passed to the database as a bound parameter (the service builds queries with SQLAlchemy expressions only), so names containing SQL characters come back verbatim.

**Why pending is included by default:** with `AUTO_APPROVE_PURCHASES` off, purchases wait in Pending, and the report is used to see what was taken from the fridge, approved or not. Rejected purchases are excluded by default; cancelled ones (undone by the member) are never reported. This also means cost and profit in the default report include pending purchases, whereas the fiscal period statistics count only approved ones.

### What it returns

`ReportService.purchase_report()` runs one grouped query by `(user, product)` with the item count, the amount and the [profit aggregates](Money-and-Ledger.md#cost-price-and-profit), then folds the rows into two views:

| Field | Content |
|---|---|
| `total_items`, `total_amount` | Units and euros in the window. Amounts are what was **charged** (from `transactions.amount`), not the product's current price, and are reported as positive numbers. |
| `total_cost`, `total_profit`, `margin_pct`, `cost_missing_items` | Profit on the purchases with a known cost price; `null` when none had one. |
| `by_product[]` | Per product: `items`, `amount`, `cost`, `profit`, `margin_pct`, `cost_missing_items`. Sorted by items (most first), then name. |
| `by_user[]` | Per member: `items`, `amount`, and a `products[]` breakdown. Sorted by amount spent (most first), then name. |
| `user_count` | Number of members who bought something. |
| `transactions[]` | The individual purchases, newest first, in the same shape as other transaction lists. |
| `transaction_count`, `transactions_truncated` | The list is capped at 500 rows (`TRANSACTION_LIST_LIMIT`); the totals are not. `transactions_truncated` is true when rows were left out. |
| `start`, `end`, `statuses` | The window and the statuses used, echoed back. |

Product names and emojis come from the current product row, so a renamed product shows its new name in older windows too.

### Frontend

The admin Reports page offers presets (Today, Since yesterday 18:00, Last 24 h, This week, This month) computed in the browser's local time, with the end set to the start of the next minute so purchases made "now" fall inside. Times are sent with `toISOString()`, i.e. in UTC. "Since yesterday 18:00" is the default, matching a typical evening in the guild room.

## CSV exports

### Download flow

Telegram's in-app download can't send the `Authorization: tma ...` header that every other API call carries (see [Authentication and Roles](Authentication-and-Roles.md)). Exports therefore use a two-step flow with a short-lived signed link:

```mermaid
sequenceDiagram
    participant A as Admin (Mini App)
    participant B as Backend
    A->>B: POST /api/admin/exports {kind, format, ...} (tma auth)
    B->>B: validate params, audit "report.export"
    B-->>A: {url: "/api/exports/<token>", file_name}
    A->>B: GET /api/exports/<token> (no auth header)
    B->>B: verify signature and expiry, re-check admin
    B-->>A: CSV file (attachment)
```

1. **`POST /api/admin/exports`** (admin). The body is validated (see the kinds below) and an audit entry `report.export` is written, labelled e.g. `Purchase summary (piikki-purchases-summary-2026-11-01_2026-11-10.csv)`. The response is `{url, file_name}`.
2. **`GET /api/exports/{token}`** (no authentication header). The token itself is the credential.
   - An invalid signature, a malformed token or an expired one gives **404** ("This download link has expired").
   - The admin who asked for the link must **still** be an active admin at download time, else **403**.
   - The file is built at download time (so it reflects the data then, not when the link was made) and returned as `text/csv; charset=utf-8` with `Content-Disposition: attachment; filename="..."` and `Cache-Control: no-store`.
3. In the Mini App, [api/exports.ts](../frontend/src/api/exports.ts) passes the absolute URL to `Telegram.WebApp.downloadFile()` when the client supports Bot API 8.0 or later, which opens Telegram's own download sheet. Elsewhere (a browser, older clients) it clicks a temporary `<a download>` link.

### The token

`exports.sign()` and `exports.verify()` implement a small signed token (similar in spirit to a JWT, but simpler):

```
<base64url(JSON payload)>.<base64url(HMAC-SHA256(key, payload part))>
```

- The payload is `{"kind", "format", "params", "admin": <user id>, "exp": <unix time>}`. It is signed but **not encrypted**: anyone holding the link can read the parameters, but cannot change them.
- `LINK_TTL_SECONDS = 300`: a link works for five minutes. It can be used more than once within that time; it is not single-use.
- The signing key is `SHA-256("skilta-piikki export link:" + BOT_TOKEN)`, so links survive a backend restart and differ between deployments with different bots. Without a `BOT_TOKEN` (local development) a random key is generated per process, so links break on restart.
- The signature is compared with `hmac.compare_digest` (constant time).

### Export kinds

| `kind` | Extra request fields | File name | Columns |
|---|---|---|---|
| `report_summary` | `start`, `end` (required), `statuses` | `piikki-purchases-summary-<start>_<end>.csv` | Product, Items, Revenue €, Cost €, Profit €, Margin %, Items without cost price; plus a final **Total** row. Same data as `by_product` in the purchase report. |
| `report_transactions` | `start`, `end` (required), `statuses` | `piikki-purchases-transactions-<start>_<end>.csv` | Time, Member, Product, Quantity, Amount €, Cost per item €, Status, Note. One row per purchase, **oldest first, not capped** (unlike the 500-row list in the JSON report). |
| `fiscal_periods` | none | `piikki-fiscal-periods.csv` | Started, Ended, Purchases, Purchases €, Profit €, Margin %, Items without cost price, Payments, Payments €, Debt €, Debt collected €, Debt written off €, Debt outstanding €. One row per period, oldest first; figures from `period_stats()` (see [Period statistics](Money-and-Ledger.md#period-statistics)). |
| `fiscal_debts` | `period_id` (required) | `piikki-fiscal-debts-period-<id>.csv` | Member, Debt €, Status, Paid. The debts created when that period closed, largest first. |

Request validation (in `_params()` of [routers/exports.py](../backend/app/routers/exports.py)):

- `format` defaults to `excel_fi`; `statuses` defaults to `approved` + `pending` and accepts the same three values as the report.
- Report kinds without `start` / `end` get a 400, and `start >= end` gets a 400.
- `fiscal_debts` with a missing or unknown `period_id` gets a 404.
- An unknown `kind` or `format` gets a 422.

The dates in report file names are the Helsinki calendar dates of `start` and `end`.

### Formats

The admin picks the format next to the download buttons; the choice is remembered per browser in `localStorage` (`piikki.csvFormat`), defaulting to Excel (FI).

| | `excel_fi` (Excel (FI)) | `standard` (Standard CSV) |
|---|---|---|
| Intended for | Finnish-locale Excel, which opens it straight into columns | Google Sheets, LibreOffice, scripts |
| Delimiter | `;` | `,` |
| Decimal separator | `,` (`7,50`) | `.` (`7.50`) |
| Date and time | `8.11.2026 20:30` (`d.m.yyyy HH:MM`) | `2026-11-08 20:30` |
| Line ends | CRLF | LF |
| Byte order mark | UTF-8 BOM, so Excel shows `ä` and `€` correctly | none |

Both formats share these rules:

- **Times** are converted from stored UTC to **Europe/Helsinki** local time, to the minute.
- **Money** is rounded to cents with two decimals; an unknown value (no cost price, no profit, not yet paid) is an empty cell. Purchase amounts are positive.
- **Percentages** have one decimal.
- **Free text** (member names, product names, notes) that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is prefixed with `'`, so a spreadsheet shows it as text instead of running it as a formula (CSV formula injection). For example a member named `=HYPERLINK(1)` is exported as `'=HYPERLINK(1)`.
- Quoting follows Python's `csv` module (fields containing the delimiter, quotes or newlines are quoted).

Example, the same summary row in both formats (from [test_exports.py](../backend/tests/test_exports.py)):

```
Olut;3;7,50;3,00;4,50;60,0;0      <- excel_fi
Olut,3,7.50,3.00,4.50,60.0,0      <- standard
```

### Where the buttons are

- **Reports page**: *Summary* (`report_summary`) and *Transactions* (`report_transactions`) for the window and statuses on screen.
- **Fiscal page**: *All periods* (`fiscal_periods`) and, once a closed period is opened, *Its debts* (`fiscal_debts`) for that period.

### Adding an export kind

1. Add the name to `Kind` and a builder function returning a `CsvTable` to `_BUILDERS` in [services/exports.py](../backend/app/services/exports.py); extend `file_name()`.
2. Use `table.money()`, `table.pct()`, `table.when()` and `table.text()` for cells so both formats and the formula escaping apply.
3. Add a label to `_LABELS` and any parameter validation to `_params()` in [routers/exports.py](../backend/app/routers/exports.py). Only put JSON-serialisable values in `params`, since they travel inside the token.
4. Add the kind to `ExportKind` in [api/exports.ts](../frontend/src/api/exports.ts) and a button via `ExportButtons`.
5. Extend [test_exports.py](../backend/tests/test_exports.py), checking both formats.
