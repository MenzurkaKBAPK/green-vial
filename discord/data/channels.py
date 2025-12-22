"""Configured Discord channel database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class Channels(SqlAlchemyBase):
    """Describe a Discord channel assigned to a bot feature."""

    __tablename__ = "channels"
    __table_args__ = (
        sa.UniqueConstraint(
            "server_id", "channel_id", name="uq_channels_server_channel"
        ),
    )

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    server_id = sa.Column(
        sa.Integer, sa.ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    channel_id = sa.Column(sa.BigInteger, nullable=False)
    channel_type = sa.Column(sa.Integer, nullable=False)

    server = orm.relationship("Server")
