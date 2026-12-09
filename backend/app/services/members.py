"""Member lifecycle helpers shared by the user endpoints."""

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.models.fiscal_debt import FiscalDebt
from app.models.reward_grant import RewardGrant
from app.models.slot_machine_spin import SlotMachineSpin
from app.models.transaction import Transaction


def has_history(db: Session, user_id: int) -> bool:
    """Whether any records point at this user, which a hard delete would break."""
    return db.scalar(
        select(
            or_(
                exists().where(Transaction.user_id == user_id),
                exists().where(FiscalDebt.user_id == user_id),
                exists().where(SlotMachineSpin.user_id == user_id),
                exists().where(RewardGrant.user_id == user_id),
            )
        )
    )
