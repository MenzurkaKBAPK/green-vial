"""Initial records required by a newly created remote database."""

from sqlalchemy.orm import Session

from .permissions import UserPermissions
from .users import User


def ensure_owner(discord_user_id: int | None, db_sess: Session) -> bool:
    """Grant the configured bot owner the highest application permission level.

    Args:
        discord_user_id: External Discord owner ID, or ``None`` to skip seeding.
        db_sess: Active SQLAlchemy session.

    Returns:
        ``True`` when a user or permission record was created or updated.

    Raises:
        RuntimeError: If no owner is configured for an empty permission table.
    """
    if discord_user_id is None:
        if db_sess.query(UserPermissions.id).first() is None:
            raise RuntimeError(
                "DISCORD_OWNER_ID is required when the permission table is empty"
            )
        return False
    user = db_sess.query(User).filter_by(user_id=discord_user_id).first()
    changed = False
    if user is None:
        user = User(user_id=discord_user_id)
        db_sess.add(user)
        db_sess.flush()
        changed = True
    permissions = db_sess.query(UserPermissions).filter_by(user_id=user.id).first()
    if permissions is None:
        db_sess.add(UserPermissions(user_id=user.id, permission_level=0))
        return True
    if permissions.permission_level != 0:
        permissions.permission_level = 0
        changed = True
    return changed
