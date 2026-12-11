# Slot Machine

A simple three-reel slot machine members can play from the home screen. Every spin costs a fixed 1.00 €, the result is decided on the server, and the net result (win minus bet) goes straight onto the member's balance as an approved `game` transaction. Admins can switch the machine on and off and see house profit and per-player results.

Main code:

| Concern | File |
|---|---|
| Game logic, payout table, RTP | [services/slot_machine.py](../backend/app/services/slot_machine.py) |
| Endpoints | [routers/slot_machine.py](../backend/app/routers/slot_machine.py), [schemas/slot_machine.py](../backend/app/schemas/slot_machine.py) |
| Spin record | [models/slot_machine_spin.py](../backend/app/models/slot_machine_spin.py) |
| On/off setting | [models/app_setting.py](../backend/app/models/app_setting.py) |
| Migrations | [003_add_slot_machine.py](../backend/alembic/versions/003_add_slot_machine.py), [004_add_app_settings.py](../backend/alembic/versions/004_add_app_settings.py), [009_complete_ledger.py](../backend/alembic/versions/009_complete_ledger.py) |
| UI | [SlotMachinePage.tsx](../frontend/src/pages/SlotMachinePage.tsx), [AdminSlotMachinePage.tsx](../frontend/src/pages/AdminSlotMachinePage.tsx) |

## Rules as implemented

### Bet

The bet is fixed at `SlotMachineService.BET_AMOUNT = 1.00 €`. The spin request body is empty; there is no way to choose a bet.

### Reels and weights

Each of the three reels independently picks a symbol with `random.choices` using these weights (total 100):

| Symbol | Key | Weight | P(one reel) |
|---|---|---|---|
| 🍒 | `cherry` | 30 | 30 % |
| 🍋 | `lemon` | 25 | 25 % |
| 🍊 | `orange` | 21 | 21 % |
| 🍇 | `plum` | 15 | 15 % |
| 🔔 | `bell` | 6 | 6 % |
| 7️⃣ | `seven` | 3 | 3 % |

The backend only knows the keys; the frontend maps them to emojis.

### Payouts

| Result | Pays (total returned, bet included) | Net for the member | Probability | About 1 in |
|---|---|---|---|---|
| 3 × seven | 50.00 € | +49.00 € | 0.0027 % | 37 037 |
| 3 × bell | 40.00 € | +39.00 € | 0.0216 % | 4 630 |
| 3 × plum | 20.00 € | +19.00 € | 0.3375 % | 296 |
| 3 × orange | 15.00 € | +14.00 € | 0.9261 % | 108 |
| 3 × lemon | 7.00 € | +6.00 € | 1.5625 % | 64 |
| 3 × cherry | 4.00 € | +3.00 € | 2.7 % | 37 |
| Any two matching | 1.00 € (bet back) | 0.00 € | 50.43 % | 2 |
| No match | 0.00 € | −1.00 € | 44.02 % | 2.3 |

Any three of a kind: 5.55 %. The payout is `multiplier × bet`, rounded to cents. "Two matching" means exactly two of the three reels show the same symbol, in any positions.

### Return to player

The theoretical RTP from these weights and payouts is **93.81 %** (three-of-a-kind contributes about 43.4 percentage points, bet-back on pairs about 50.4). In other words the house keeps about 6.2 cents per spin on average. `SlotMachineService.get_theoretical_rtp()` computes this exactly and it is returned by both stats endpoints. (The service docstring says "Target RTP: ~92%", which is out of date.) Running `python -m app.services.slot_machine` from `backend/` prints the theoretical RTP and simulates a million spins.

## A spin, step by step

`POST /api/slot-machine/spin` (active members only):

1. **Toggle.** If the machine is disabled: `403 "Slot machine is currently disabled."`.
2. **Blacklist limit.** If `user.balance < -49`: `400 "You have reached the blacklist limit (-50.00€). Cannot gamble further!"`. A member at exactly −49.00 € may still spin and can end at −50.00 €, which is the lowest a spin can take them. Only the tab balance counts; open fiscal debts from earlier periods are not considered.
3. **Spin** on the server.
4. **Ledger.** One `Transaction(type="game", amount=win − bet, status="approved", created_by_id=user, note="Slot machine: cherry lemon plum")` is added, and the balance changes by the same amount with an atomic `UPDATE ... SET balance = balance + :delta`. So a losing spin is −1.00, a pair is 0.00, three cherries +3.00.
5. **Spin record.** A `slot_machine_spins` row stores `bet_amount`, `win_amount`, the symbols as a JSON string, and `transaction_id` linking it to the game transaction.
6. Everything commits together; the response contains `symbols`, `win_amount`, `bet_amount` and `new_balance`.

Members see spins in their history as 🎰 "Slot machine" entries ([TransactionItem.tsx](../frontend/src/components/TransactionItem.tsx) parses the symbols out of the note; spins from before the ledger migration have the note just "Slot machine"). See [Money-and-Ledger](Money-and-Ledger.md) for why every balance change is a transaction.

Migration 009 introduced the `game` transaction type and `slot_machine_spins.transaction_id`, and backfilled a `game` transaction for every older spin.

## The on/off toggle

The toggle is an `app_settings` row with key `slot_machine_enabled` and value `"true"` or `"false"` (migration 004 inserts it as `"true"`). If the row is missing, the machine counts as **enabled**.

- `GET /api/slot-machine/status` (active members) returns `{"enabled": bool}`.
- `PUT /api/slot-machine/admin/toggle` (admins) with `{"enabled": bool}` upserts the row and writes a `slot_machine.toggle` audit entry with `{"enabled": {"from", "to"}}`. The audit page shows it as "Turned the slot machine on/off".

When disabled, the home screen still shows the 🎰 button; the slot machine page shows "Slot machine is currently disabled." and greys out the spin button, and the backend refuses spins.

## Member endpoints

| Method | Path | Returns |
|---|---|---|
| `GET` | `/api/slot-machine/status` | `{enabled}` |
| `POST` | `/api/slot-machine/spin` | Result of one spin (see above). |
| `GET` | `/api/slot-machine/history?limit=50` | The caller's most recent spins. |
| `GET` | `/api/slot-machine/stats` | The caller's totals: spins, total bet, total won, net, biggest win, theoretical RTP. |

## Admin stats

`GET /api/slot-machine/admin/stats?scope=fiscal_period|all_time` (default `fiscal_period`). With `fiscal_period`, only spins since the start of the current open fiscal period are counted; if there is no open period, all spins are counted.

| Field | Meaning |
|---|---|
| `total_spins`, `total_bet`, `total_won` | Totals over the scope. |
| `house_profit` | `total_bet − total_won`; positive means the organisation is ahead. |
| `actual_rtp` | `total_won / total_bet × 100` (0 when nothing was bet). |
| `theoretical_rtp` | 93.81. |
| `top_winners` | **Every** player in scope with spins, total bet, total won and net, ordered by net result descending (not limited to a top N). |
| `period_start`, `period_end` | Start of the period in scope (`period_end` is always `null`). |
| `enabled` | Current toggle state. |

[AdminSlotMachinePage.tsx](../frontend/src/pages/AdminSlotMachinePage.tsx) shows the toggle, a scope switch (current fiscal period / all time), the totals with house profit coloured by sign, and the player list. Deleted members appear under their anonymized name ("Deleted member #id").

## Frontend notes

[SlotMachinePage.tsx](../frontend/src/pages/SlotMachinePage.tsx) animates random symbols for two seconds while the request runs, then shows the server's symbols and "You won X €" or "Better luck next time!", with a "JACKPOT" toast when the win is 50 €. It repeats the `balance < -49` check client-side and disables the button, but the server check is the one that counts.
