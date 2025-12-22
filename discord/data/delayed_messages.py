"""Scheduled direct-message database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class DelayedMessage(SqlAlchemyBase):
    """Store a Discord direct message until its scheduled delivery time."""

    __tablename__ = "delayed_messages"

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)

    from_user_id = sa.Column(
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_user_id = sa.Column(
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    message = sa.Column(sa.Text, nullable=False)

    day = sa.Column(sa.Integer, nullable=False)
    month = sa.Column(sa.Integer, nullable=False)
    year = sa.Column(sa.Integer, nullable=False)
    hour = sa.Column(sa.Integer, nullable=False)
    minute = sa.Column(sa.Integer, nullable=False)

    from_user = orm.relationship(
        "User",
        foreign_keys=[from_user_id],
        back_populates="sent_delayed_messages",
    )
    to_user = orm.relationship(
        "User",
        foreign_keys=[to_user_id],
        back_populates="received_delayed_messages",
    )

    def __repr__(self) -> str:
        """Return a concise representation useful in logs and debugging.

        Returns:
            A string containing delivery time, participants, and message text.
        """
        return (
            f"<DelayedMessage> [{self.day}.{self.month}.{self.year} "
            f"{self.hour}:{self.minute}] [{self.from_user_id} -> "
            f"{self.to_user_id}] {self.message}"
        )
