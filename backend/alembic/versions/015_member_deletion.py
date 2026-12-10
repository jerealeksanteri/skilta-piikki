"""deleting members by anonymizing them

- users.deleted_at: set when an admin deletes (anonymizes) a deactivated
  member. The row stays so their history keeps adding up.
- fiscal_debts.status may be 'written_off': an unpaid debt cancelled when
  its member was deleted.

Revision ID: 015_member_deletion
Revises: 014_user_approved_at
Create Date: 2026-12-10 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "015_member_deletion"
down_revision: str | None = "014_user_approved_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(), nullable=True))
    op.drop_constraint("ck_fiscal_debt_status", "fiscal_debts", type_="check")
    op.create_check_constraint(
        "ck_fiscal_debt_status",
        "fiscal_debts",
        "status IN ('unpaid', 'payment_pending', 'paid', 'written_off')",
    )


def downgrade() -> None:
    # The old constraint has no 'written_off'; those debts go back to unpaid.
    op.execute("UPDATE fiscal_debts SET status = 'unpaid' WHERE status = 'written_off'")
    op.drop_constraint("ck_fiscal_debt_status", "fiscal_debts", type_="check")
    op.create_check_constraint(
        "ck_fiscal_debt_status",
        "fiscal_debts",
        "status IN ('unpaid', 'payment_pending', 'paid')",
    )
    op.drop_column("users", "deleted_at")
