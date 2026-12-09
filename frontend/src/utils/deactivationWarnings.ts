import type { User } from '../types';

const eur = (amount: number) => `${amount.toFixed(2)} €`;

/** What a member still owes or is owed, one line each; empty when nothing is open. */
export function openMoneyLines(u: User): string[] {
  const lines: string[] = [];
  if (u.balance < 0) lines.push(`User still has unpaid debt: ${eur(-u.balance)}`);
  if (u.fiscal_debt_total > 0) lines.push(`User still has unpaid fiscal debts: ${eur(u.fiscal_debt_total)}`);
  if (u.balance > 0) lines.push(`User has ${eur(u.balance)} of credit`);
  return lines;
}

/** Confirm text for deactivating one member, or null when nothing is owed either way. */
export function deactivateConfirmText(u: User): string | null {
  const lines = openMoneyLines(u);
  if (lines.length === 0) return null;
  return `${lines.join('\n')}\n\nAre you sure you want to deactivate ${u.first_name}?`;
}

const members = (n: number) => `${n} ${n === 1 ? 'member' : 'members'}`;
const verb = (n: number, one: string, many: string) => `${members(n)} ${n === 1 ? one : many}`;

/** Confirm text for Deactivate All, summarising what the affected members still owe or are owed. */
export function deactivateAllConfirmText(users: User[]): string {
  const affected = users.filter((u) => u.is_active && !u.is_admin);
  const sum = (list: User[], amount: (u: User) => number) => list.reduce((t, u) => t + amount(u), 0);

  const owing = affected.filter((u) => u.balance < 0);
  const withDebts = affected.filter((u) => u.fiscal_debt_total > 0);
  const withCredit = affected.filter((u) => u.balance > 0);

  const parts: string[] = [];
  if (owing.length) parts.push(`${verb(owing.length, 'still owes', 'still owe')} ${eur(-sum(owing, (u) => u.balance))} (balance)`);
  if (withDebts.length) {
    parts.push(`${verb(withDebts.length, 'has', 'have')} ${eur(sum(withDebts, (u) => u.fiscal_debt_total))} of unpaid fiscal debts`);
  }
  if (withCredit.length) parts.push(`${verb(withCredit.length, 'has', 'have')} ${eur(sum(withCredit, (u) => u.balance))} of credit`);

  const summary = parts.length ? `\n\n${parts.join('.\n')}.` : '';
  return `Deactivate ${members(affected.length)} (all non-admins)?${summary}\n\nBalances and debts are kept.`;
}
