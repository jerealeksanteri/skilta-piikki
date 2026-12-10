import type { DeletionPreview, User } from '../types';

const eur = (amount: number) => `${amount.toFixed(2)} €`;

/** Confirm text for deleting (anonymizing) a deactivated member. */
export function deleteConfirmText(u: User, preview: DeletionPreview): string {
  const lines: string[] = [];
  if (preview.balance < 0) lines.push(`• ${eur(-preview.balance)} unpaid balance will be written off`);
  if (preview.fiscal_debt_to_write_off > 0) {
    lines.push(`• ${eur(preview.fiscal_debt_to_write_off)} unpaid fiscal debts will be written off`);
  }
  if (preview.balance > 0) lines.push(`• ${eur(preview.balance)} of credit will be forfeited`);
  lines.push(`• Their history stays in reports as "Deleted member #${u.id}"`);
  return `Permanently delete ${u.first_name}?\n\n${lines.join('\n')}\n\nThis cannot be undone.`;
}
