"""Per-user Discord activity statistics database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class Stats(SqlAlchemyBase):
    """Track a user's message count within one Discord server."""

    __tablename__ = "stats"
    __table_args__ = (
        sa.UniqueConstraint("user_id", "server_id", name="uq_stats_user_server"),
    )

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    user_id = sa.Column(
        sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    server_id = sa.Column(
        sa.Integer, sa.ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    message_count = sa.Column(sa.Integer, nullable=False, default=0)

    user = orm.relationship("User", back_populates="stats")
    server = orm.relationship("Server", back_populates="stats")
