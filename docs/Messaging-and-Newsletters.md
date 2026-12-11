# Messaging and Newsletters

The backend talks to members through the Telegram bot in two ways. **Event messages** are short automatic notices ("Your payment of 5.00 € has been approved!") sent when something happens to a member; their texts are admin-editable templates that can be switched off one by one. **Newsletters** are free-form formatted broadcasts an admin writes and sends to every active member or to admins only. Both go out through a single function, `send_message()`, which in `DEV_MODE` only logs.

Main code:

| Concern | File |
|---|---|
| Telegram Bot API call | [services/telegram_bot.py](../backend/app/services/telegram_bot.py) |
| Event messages from templates | [services/messaging.py](../backend/app/services/messaging.py) |
| Template model and endpoints | [models/message_template.py](../backend/app/models/message_template.py), [routers/messages.py](../backend/app/routers/messages.py) |
| Default templates | [seed.py](../backend/app/seed.py) |
| Newsletters | [services/newsletters.py](../backend/app/services/newsletters.py), [routers/newsletters.py](../backend/app/routers/newsletters.py), [models/newsletter.py](../backend/app/models/newsletter.py) |
| HTML sanitizer | [services/telegram_html.py](../backend/app/services/telegram_html.py) |
| Editor markup → HTML | [telegramMarkup.ts](../frontend/src/utils/telegramMarkup.ts) |
| Admin UI | [AdminMessagesPage.tsx](../frontend/src/pages/AdminMessagesPage.tsx), [AdminNewsletterPage.tsx](../frontend/src/pages/AdminNewsletterPage.tsx) |
| Tests | [test_newsletters.py](../backend/tests/test_newsletters.py), [test_telegram_html.py](../backend/tests/test_telegram_html.py) |

## Sending: `send_message()`

`send_message(telegram_id, text, parse_mode=None)` in [telegram_bot.py](../backend/app/services/telegram_bot.py) is the only code that contacts Telegram. It returns `True` on success and never raises:

| Situation | Behaviour |
|---|---|
| `DEV_MODE=true` | Logs `[DEV] Would send to <id>: <text>` at INFO and returns `True`. Nothing is sent. |
| `BOT_TOKEN` empty | Logs a warning, returns `False`. |
| Otherwise | Synchronous `httpx.post` to `https://api.telegram.org/bot<token>/sendMessage` with `chat_id`, `text` and optional `parse_mode`, 10 s timeout. A non-200 answer or an exception is logged and returns `False`. |

There is no retry or queue: a message that fails is lost (and logged). Calls are made inline in the request (or job) thread, so a slow Telegram API slows that request down. See [Configuration](Configuration.md) for `BOT_TOKEN` and `DEV_MODE`.

Because `DEV_MODE` makes every send "succeed", newsletters sent in dev report everyone as delivered.

## Event messages

### Which events send what

| `event_type` | Sent when | To | Variables |
|---|---|---|---|
| `user_approved` | `PUT /users/{id}/activate`: approving a registration **and** reactivating a deactivated member | the member | `{user}` |
| `user_deactivated` | `PUT /users/{id}/deactivate` (not "Deactivate All", which messages nobody) | the member | `{user}` |
| `user_promoted` | `PUT /users/{id}/promote` | the member | `{user}` |
| `user_demoted` | `PUT /users/{id}/demote` | the member | `{user}` |
| `payment_approved` | an admin approves a `payment` transaction, **after the undo window (plus 5 s grace) closes** | the member | `{user}`, `{amount}` |
| `payment_rejected` | an admin rejects a `payment` transaction, after the undo window | the member | `{user}`, `{amount}` |
| `debt_payment_approved` | an admin approves a fiscal debt payment, or marks a debt paid directly | the member | `{user}`, `{amount}` |
| `debt_payment_rejected` | an admin rejects a fiscal debt payment | the member | `{user}`, `{amount}` |
| `fiscal_period_closed` | a fiscal period is closed; one message per **active** member whose negative balance became a debt | each debtor | `{user}`, `{amount}` (the debt) |
| `reward_granted` | a reward is granted, manually or by the scheduler | each grantee | `{user}`, `{reward_name}`, `{amount}` |

`{user}` is the member's first name; `{amount}` is formatted with two decimals and no currency sign (templates add "€" themselves).

Purchase approvals/rejections send nothing. Payment decisions are held: the decision takes effect at once, but the message is only sent when the undo window (`UNDO_WINDOW_SECONDS`, default 60 s) closes, so an undone approval is never announced. The `send_decision_notices` job sends due messages every 10 seconds, and finishing a decision early (`PUT /api/transactions/{id}/finish-decision`) sends its message immediately. See [Money-and-Ledger](Money-and-Ledger.md) and [Scheduled-Jobs](Scheduled-Jobs.md).

All other events are sent right after the change is committed, so a failed message never rolls back the change.

### `send_event_message` and `send_bulk_event_message`

[messaging.py](../backend/app/services/messaging.py) looks up the template by `event_type` and `is_active = true`, renders it, and calls `send_message` without `parse_mode`:

- No template row, or the template is disabled → nothing is sent (`False` / `0`).
- The member is deleted (`deleted_at` set) → skipped, since their `telegram_id` is a placeholder. See [Members-Lifecycle](Members-Lifecycle.md#delete-anonymize).
- Rendering is done by `render()`, a strict substitute for `str.format`: only bare `{name}` placeholders from the event's list in `EVENT_VARIABLES` are filled in, and `{{` / `}}` are literal braces. A template that breaks these rules can't be saved (see below), but one stored before that check existed is logged and its message skipped. The action that sent it still succeeds.
- The bulk variant loads the template once, renders per member, and returns how many sends succeeded.

### Templates

Table `message_templates`: `id`, `event_type` (unique), `template` (text), `is_active`, timestamps.

The ten defaults in `MESSAGE_TEMPLATES` in [seed.py](../backend/app/seed.py) are inserted by `seed()` on application startup, but **only if the table is empty**. Adding a new event type therefore needs a migration (or a manual insert) for existing databases; adding it to `seed.py` alone only affects fresh installs. There is no API to create or delete templates.

Writing templates:

- They are **plain text**. Event messages are sent without `parse_mode`, so HTML tags or newsletter markers appear literally.
- Placeholders use `{name}`. A literal brace must be doubled (`{{`, `}}`).
- Only the variables listed above are available for each event (`EVENT_VARIABLES` in [messaging.py](../backend/app/services/messaging.py), which must match what the callers pass). Positional `{0}`, attribute or index access (`{user.x}`, `{user[0]}`), conversions (`{user!r}`) and format specs (`{amount:>8}`) are not allowed.
- Saving a template checks all of this and answers `400` with what's wrong and which placeholders the event can use, for example `Unknown placeholder {name}. This message can use: {user}, {amount}.`

### Admin UI and endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/message-templates` | All templates, ordered by `event_type`, each with the placeholders it may use (`variables`) and `problem`: why a stored template can't be sent, or `null`. |
| `PUT` | `/api/message-templates/{id}` | Body `{template?, is_active?}`. A new `template` is checked first (`400` with the reason if it's broken); `is_active` alone is always accepted, so a broken template can be switched off. Writes a `message_template.update` audit entry with the changed fields, if any changed. |

[AdminMessagesPage.tsx](../frontend/src/pages/AdminMessagesPage.tsx) ("💬 Message Templates" in the admin menu) lists every template with a readable event name, the variables it may use (from the API's `variables`), a red "Not being sent" line when the stored template is broken, a textarea, and an **Active** checkbox. A Save button appears when something changed. Unticking Active is how an event message is switched off.

## Newsletters

### Composing

The admin writes in a small marker language in [AdminNewsletterPage.tsx](../frontend/src/pages/AdminNewsletterPage.tsx) ("📣 Send Newsletter"). `markupToTelegramHtml()` in [telegramMarkup.ts](../frontend/src/utils/telegramMarkup.ts) first HTML-escapes everything, then converts markers:

| Marker | Telegram HTML |
|---|---|
| `**bold**` | `<b>` |
| `__italic__` | `<i>` |
| `++underline++` | `<u>` |
| `~~strike~~` | `<s>` |
| `\|\|spoiler\|\|` | `<tg-spoiler>` |
| `` `code` `` | `<code>` (no other markers inside) |
| `[text](https://link)` | `<a href="...">` (http/https only) |
| `> ` at line start | consecutive quote lines become one `<blockquote>` |

The same HTML is rendered in a Telegram-style preview, so what the admin sees is what members get. A visible-character counter enforces Telegram's 4096 limit, the audience switch (Everyone / Admins only) shows how many people will receive it, and the draft (text and audience) is kept in `localStorage` until sent. Sending asks for confirmation ("Send this message to N people? This can't be undone.").

### Sending

`POST /api/admin/newsletters` with `{"audience": "everyone"|"admins", "markup": "...", "html": "..."}` (admins only). The client sends both its markup and the HTML it generated; the server never converts markup itself, it sanitizes the HTML. `NewsletterService.send()`:

1. Sanitizes `html` with `sanitize_telegram_html()` (below).
2. Rejects it with `400` if the visible text is empty, or longer than 4096 UTF-16 code units (how Telegram counts; an emoji outside the BMP counts as 2). Pydantic additionally caps the raw `markup` at 20 000 and `html` at 50 000 characters.
3. Selects recipients: `everyone` = all **active** users (admins included); `admins` = active admins. Pending, deactivated and deleted users never receive newsletters.
4. Sends to each recipient in ID order with `parse_mode="HTML"`, sleeping 0.05 s between messages to stay under Telegram's broadcast rate limit (~30 messages/s).
5. Stores a `newsletters` row (`created_by_id`, `audience`, the original `markup`, the sanitized `html`, `recipient_count`, `delivered_count`, `failed_count`) and a `newsletter.send` audit entry ("Delivered to X of Y"), then commits.

Sending happens **synchronously inside the HTTP request**: with 0.05 s per recipient plus Telegram latency, a few hundred recipients take tens of seconds. There is no scheduling or queueing of newsletters; "send" means now. If the process dies mid-send, the members already messaged got it but no `newsletters` row or audit entry is written.

### Other endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/admin/newsletters/audiences` | `{"everyone": n, "admins": n}`, counted the same way as recipients. |
| `GET` | `/api/admin/newsletters` | The 100 most recent newsletters, newest first, with the sender's name. Shown under "Sent messages". |

### Allowed HTML

[telegram_html.py](../backend/app/services/telegram_html.py) is a whitelist sanitizer built on `html.parser`, so Telegram never rejects a newsletter as malformed and nothing unexpected gets through:

- Allowed tags: `b`, `i`, `u`, `s`, `code`, `pre`, `blockquote`, `a`, `tg-spoiler`. Any other tag is dropped and its text kept (`<script>alert(1)</script>` becomes `alert(1)`).
- All attributes are stripped, except `href` on `<a>`, which must be an absolute `http`/`https` URL with a host; otherwise the `<a>` tag is dropped and the link text kept. The href is re-escaped.
- `<br>` becomes a newline.
- No tags are allowed inside `code` or `pre` (Telegram forbids it).
- Text is re-escaped (`&`, `<`, `>`), so entities in the input round-trip correctly.
- Tags are rebalanced: unclosed tags are closed at the end, stray closing tags are dropped, and misnested tags are closed in order (`<b>a<i>b</b>c</i>` → `<b>a<i>b</i></b>c`).

`visible_text()` and `visible_length()` use the same parser to measure the text Telegram will count.

Note that `pre` is allowed by the sanitizer but the editor has no marker that produces it.
