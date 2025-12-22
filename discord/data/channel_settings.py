"""Private voice-channel settings database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class ChannelSettings(SqlAlchemyBase):
    """Persist a user's private voice-channel name and permission overwrites."""

    __tablename__ = "channel_settings"
    __table_args__ = (
        sa.UniqueConstraint(
            "user_id", "server_id", name="uq_channel_settings_user_server"
        ),
    )

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    user_id = sa.Column(
        sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    server_id = sa.Column(
        sa.Integer, sa.ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    name = sa.Column(sa.String, nullable=True)
    permissions = sa.Column(sa.JSON, nullable=False, default=dict)

    user = orm.relationship("User")
    server = orm.relationship("Server")
