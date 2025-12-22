"""Discord server database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm

from .db_session import SqlAlchemyBase


class Server(SqlAlchemyBase):
    """Store a unique Discord server and its accumulated statistics."""

    __tablename__ = "servers"

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    server_id = sa.Column(sa.BigInteger, nullable=False, unique=True, index=True)

    stats = orm.relationship("Stats", back_populates="server")
