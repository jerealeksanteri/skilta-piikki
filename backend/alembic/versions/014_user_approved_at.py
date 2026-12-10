"""users.approved_at: when a member was first approved

Tells a pending registration (never approved, approved_at NULL) apart from a
deactivated member (approved before). Backfilled with created_at for users
who are active now or have any history (transactions, fiscal debts, slot
spins, reward grants).

Revision ID: 014_user_approved_at
Revises: 013_cost_price
Create Date: 2026-12-10 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "014_user_approved_at"
down_revision: str | None = "013_cost_price"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("approved_at", sa.DateTime(), nullable=True))
    op.execute(
        """
        UPDATE users SET approved_at = created_at
        WHERE is_active
           OR EXISTS (SELECT 1 FROM transactions WHERE transactions.user_id = users.id)
           OR EXISTS (SELECT 1 FROM fiscal_debts WHERE fiscal_debts.user_id = users.id)
           OR EXISTS (SELECT 1 FROM slot_machine_spins WHERE slot_machine_spins.user_id = users.id)
           OR EXISTS (SELECT 1 FROM reward_grants WHERE reward_grants.user_id = users.id)
        """
    )


def downgrade() -> None:
    op.drop_column("users", "approved_at")
