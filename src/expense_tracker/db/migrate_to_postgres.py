import argparse
import asyncio
import os

import aiosqlite

from expense_tracker.config import get_db_path, is_postgres_configured
from expense_tracker.db.connection import close_db_pools, transaction
from expense_tracker.db.migrations import init_db


async def migrate_sqlite_to_postgres(
    sqlite_path: str | None = None,
    *,
    target_user_id: str | None = None,
) -> dict[str, int]:
    """Copy all rows from a local SQLite expenses.db into the configured PostgreSQL DATABASE_URL."""
    if not is_postgres_configured():
        raise RuntimeError("DATABASE_URL must be set to a postgresql:// URL before migrating.")

    src_path = os.path.abspath(sqlite_path) if sqlite_path else get_db_path()
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"SQLite source database not found: {src_path}")

    # Ensure both source SQLite schema and destination PostgreSQL schema exist
    await init_db(src_path)
    await init_db()

    counts: dict[str, int] = {}
    conn = await aiosqlite.connect(src_path, timeout=30.0)
    conn.row_factory = aiosqlite.Row
    try:
        async def _read(sql: str) -> list[dict]:
            cur = await conn.execute(sql)
            return [dict(r) for r in await cur.fetchall()]

        users = await _read("SELECT user_id, email, name, picture, created_at, last_seen_at FROM users")
        expenses = await _read(
            "SELECT id, user_id, date, amount, category, subcategory, note, currency, payment_method, tags, created_at FROM expenses ORDER BY id ASC"
        )
        income = await _read(
            "SELECT id, user_id, date, amount, source, note, currency, created_at FROM income ORDER BY id ASC"
        )
        budgets = await _read(
            "SELECT id, user_id, category, month, amount, currency, created_at, updated_at FROM budgets ORDER BY id ASC"
        )
        recurring = await _read(
            "SELECT id, user_id, name, amount, category, subcategory, frequency, next_due_date, payment_method, note, currency, active, created_at FROM recurring_expenses ORDER BY id ASC"
        )
    finally:
        await conn.close()

    def _uid(row_uid: str) -> str:
        if target_user_id and row_uid == "default":
            return target_user_id
        return row_uid

    async with transaction() as pg:
        for u in users:
            await pg.execute(
                """
                INSERT INTO users(user_id, email, name, picture, created_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO NOTHING
                """,
                (
                    _uid(u["user_id"]),
                    u["email"],
                    u["name"],
                    u["picture"],
                    u["created_at"],
                    u["last_seen_at"],
                ),
            )
        counts["users"] = len(users)

        for e in expenses:
            await pg.execute(
                """
                INSERT INTO expenses(id, user_id, date, amount, category, subcategory, note, currency, payment_method, tags, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    e["id"],
                    _uid(e["user_id"]),
                    e["date"],
                    e["amount"],
                    e["category"],
                    e["subcategory"],
                    e["note"],
                    e["currency"],
                    e["payment_method"],
                    e["tags"],
                    e["created_at"],
                ),
            )
        counts["expenses"] = len(expenses)

        for inc in income:
            await pg.execute(
                """
                INSERT INTO income(id, user_id, date, amount, source, note, currency, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    inc["id"],
                    _uid(inc["user_id"]),
                    inc["date"],
                    inc["amount"],
                    inc["source"],
                    inc["note"],
                    inc["currency"],
                    inc["created_at"],
                ),
            )
        counts["income"] = len(income)

        for b in budgets:
            await pg.execute(
                """
                INSERT INTO budgets(id, user_id, category, month, amount, currency, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, category, month) DO NOTHING
                """,
                (
                    b["id"],
                    _uid(b["user_id"]),
                    b["category"],
                    b["month"],
                    b["amount"],
                    b["currency"],
                    b["created_at"],
                    b["updated_at"],
                ),
            )
        counts["budgets"] = len(budgets)

        for r in recurring:
            await pg.execute(
                """
                INSERT INTO recurring_expenses(id, user_id, name, amount, category, subcategory, frequency, next_due_date, payment_method, note, currency, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    r["id"],
                    _uid(r["user_id"]),
                    r["name"],
                    r["amount"],
                    r["category"],
                    r["subcategory"],
                    r["frequency"],
                    r["next_due_date"],
                    r["payment_method"],
                    r["note"],
                    r["currency"],
                    r["active"],
                    r["created_at"],
                ),
            )
        counts["recurring_expenses"] = len(recurring)

        # Advance PostgreSQL SERIAL sequences past the highest migrated id
        for tbl in ("expenses", "income", "budgets", "recurring_expenses"):
            await pg.execute(
                f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
            )

    return counts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Transfer local SQLite expenses.db data into hosted PostgreSQL (DATABASE_URL)."
    )
    parser.add_argument(
        "--sqlite-path",
        default=None,
        help="Path to SQLite database (defaults to EXPENSE_DB_PATH or ./expenses.db)",
    )
    parser.add_argument(
        "--target-user-id",
        default=None,
        help="Optional user_id (e.g. google:12345...) to remap 'default' rows to during transfer",
    )
    args = parser.parse_args()

    async def _run() -> dict[str, int]:
        try:
            return await migrate_sqlite_to_postgres(
                args.sqlite_path, target_user_id=args.target_user_id
            )
        finally:
            await close_db_pools()

    counts = asyncio.run(_run())
    print("Migration complete:", counts)


if __name__ == "__main__":
    main()
