"""Bot permission database model."""

import sqlalchemy as sa
import sqlalchemy.orm as orm
from config import PERMISSION_LEVELS

from .db_session import SqlAlchemyBase


class UserPermissions(SqlAlchemyBase):
    """Assign one application-level permission tier to a Discord user."""

    __tablename__ = "permissions"

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    user_id = sa.Column(
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    permission_level = sa.Column(sa.Integer, nullable=False)

    user = orm.relationship("User")

    def __repr__(self) -> str:
        """Return the user, numeric level, and configured role name.

        Returns:
            A concise permission record representation.
        """
        role_name = PERMISSION_LEVELS.get(self.permission_level, ("Unknown", ()))[0]
        return (
            f"<UserPermission> [{self.user_id}] {self.permission_level} -> {role_name}"
        )
