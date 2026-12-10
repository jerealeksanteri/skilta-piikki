from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, String, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from models.transaction import Transaction


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String, nullable=False)
    last_name: Mapped[str | None] = mapped_column(String, nullable=True)
    username: Mapped[str | None] = mapped_column(String, nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    balance: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    # When the member was first approved. NULL = a pending registration that was
    # never approved; set = a member (active now, or deactivated later).
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # When an admin deleted the member. The row is kept, anonymized, so their
    # transactions and debts still add up; deleted users are hidden from lists.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    added_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    transactions: Mapped[list["Transaction"]] = relationship(  # noqa: F821
        back_populates="user", foreign_keys="Transaction.user_id"
    )


@event.listens_for(User, "before_insert")
@event.listens_for(User, "before_update")
def _stamp_first_approval(_mapper, _connection, user: User) -> None:
    """Every way a user becomes active (approval, admin-added, seeds) records the first approval."""
    # On insert, is_active is None until its default (True) is applied.
    if user.is_active is not False and user.approved_at is None:
        user.approved_at = datetime.now(UTC)
