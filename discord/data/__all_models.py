"""Import every ORM model so SQLAlchemy can discover all tables."""

from . import (
    channel_settings,  # noqa: F401
    channels,  # noqa: F401
    delayed_messages,  # noqa: F401
    permissions,  # noqa: F401
    phrases,  # noqa: F401
    servers,  # noqa: F401
    stats,  # noqa: F401
    users,  # noqa: F401
)
