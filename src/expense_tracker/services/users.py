from typing import Any

from expense_tracker.core.context import AuthenticatedUser
from expense_tracker.core.validators import now_iso
from expense_tracker.db import transaction


async def upsert_user_profile(user: AuthenticatedUser) -> dict[str, Any]:
    """Persist or update the authenticated user's profile and last_seen_at timestamp."""
    ts = now_iso()
    async with transaction() as db:
        row = await db.fetch_one(
            """
            INSERT INTO users(user_id, email, name, picture, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                email = CASE WHEN excluded.email != '' THEN excluded.email ELSE users.email END,
                name = CASE WHEN excluded.name != '' THEN excluded.name ELSE users.name END,
                picture = CASE WHEN excluded.picture != '' THEN excluded.picture ELSE users.picture END,
                last_seen_at = excluded.last_seen_at
            RETURNING *
            """,
            (user.user_id, user.email, user.name, user.picture, ts, ts),
        )
        assert row is not None
    return row
