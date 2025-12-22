"""Discord user database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class User(SqlAlchemyBase):
    """Store a unique Discord user and its related application records."""

    __tablename__ = "users"

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    user_id = sa.Column(sa.BigInteger, nullable=False, unique=True, index=True)

    stats = orm.relationship("Stats", back_populates="user")
    sent_delayed_messages = orm.relationship(
        "DelayedMessage",
        foreign_keys="DelayedMessage.from_user_id",
        back_populates="from_user",
    )
    received_delayed_messages = orm.relationship(
        "DelayedMessage",
        foreign_keys="DelayedMessage.to_user_id",
        back_populates="to_user",
    )
