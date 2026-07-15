"""Integration tests for the SQLAlchemy schema on an empty database."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

DISCORD_ROOT = Path(__file__).resolve().parents[1] / "discord"
sys.path.insert(0, str(DISCORD_ROOT))

from data import db_session  # noqa: E402
from data.bootstrap import ensure_owner  # noqa: E402
from data.delayed_messages import DelayedMessage  # noqa: E402
from data.permissions import UserPermissions  # noqa: E402
from data.servers import Server  # noqa: E402
from data.users import User  # noqa: E402


class DatabaseTests(unittest.TestCase):
    """Verify empty-schema creation, relationships, and transaction rollback."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create all application tables in an empty in-memory database."""
        db_session.global_init("sqlite+pysqlite:///:memory:")

    @classmethod
    def tearDownClass(cls) -> None:
        """Dispose the in-memory engine after the test class completes."""
        db_session.dispose()

    def test_delayed_message_uses_internal_foreign_keys(self) -> None:
        """Resolve both message participants through ORM relationships."""
        with db_session.session_scope() as session:
            sender = User(user_id=11111111111111111)
            recipient = User(user_id=22222222222222222)
            session.add_all([sender, recipient])
            session.flush()
            session.add(
                DelayedMessage(
                    from_user_id=sender.id,
                    to_user_id=recipient.id,
                    message="hello",
                    day=1,
                    month=1,
                    year=2030,
                    hour=12,
                    minute=0,
                )
            )
        with db_session.session_scope() as session:
            message = session.query(DelayedMessage).one()
            self.assertEqual(11111111111111111, message.from_user.user_id)
            self.assertEqual(22222222222222222, message.to_user.user_id)

    def test_session_scope_rolls_back_failures(self) -> None:
        """Leave no partial row behind when a transaction raises."""
        with (
            self.assertRaisesRegex(RuntimeError, "rollback"),
            db_session.session_scope() as session,
        ):
            session.add(Server(server_id=33333333333333333))
            raise RuntimeError("rollback")
        with db_session.session_scope() as session:
            self.assertIsNone(
                session.query(Server).filter_by(server_id=33333333333333333).first()
            )

    def test_empty_database_can_bootstrap_an_owner(self) -> None:
        """Seed an idempotent top-level permission for the configured owner."""
        owner_id = 44444444444444444
        with db_session.session_scope() as session:
            self.assertTrue(ensure_owner(owner_id, session))
        with db_session.session_scope() as session:
            self.assertFalse(ensure_owner(owner_id, session))
            permissions = session.query(UserPermissions).one()
            self.assertEqual(0, permissions.permission_level)

    def test_empty_permission_table_requires_configured_owner(self) -> None:
        """Reject a fresh deployment that would have no authorized user."""
        with db_session.session_scope() as session:
            session.query(UserPermissions).delete()
            session.query(User).delete()
        with (
            db_session.session_scope() as session,
            self.assertRaisesRegex(RuntimeError, "DISCORD_OWNER_ID"),
        ):
            ensure_owner(None, session)

    def test_failed_initialization_does_not_publish_broken_state(self) -> None:
        """Dispose a failed engine and allow a clean initialization retry."""
        db_session.dispose()
        try:
            with (
                patch.object(
                    db_session.SqlAlchemyBase.metadata,
                    "create_all",
                    side_effect=RuntimeError("schema failure"),
                ),
                self.assertRaisesRegex(RuntimeError, "schema failure"),
            ):
                db_session.global_init("sqlite+pysqlite:///:memory:")
            with self.assertRaisesRegex(RuntimeError, "not initialized"):
                db_session.create_session()
        finally:
            db_session.global_init("sqlite+pysqlite:///:memory:")


if __name__ == "__main__":
    unittest.main()
