"""Random response phrase database model."""

import sqlalchemy as sa

from .db_session import SqlAlchemyBase


class Phrase(SqlAlchemyBase):
    """Store one phrase that the Discord bot can send at random."""

    __tablename__ = "phrases"

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    phrase = sa.Column(sa.Text, nullable=False)
