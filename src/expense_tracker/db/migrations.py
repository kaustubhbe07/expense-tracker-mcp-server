import os

import aiosqlite

from expense_tracker.config import PostgresConfig, get_db_path, is_postgres_configured
from expense_tracker.db.connection import (
    get_loop_lock,
    get_pg_pool,
    mark_db_initialized,
)

POSTGRES_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS users(
        user_id TEXT PRIMARY KEY,
        email TEXT DEFAULT '',
        name TEXT DEFAULT '',
        picture TEXT DEFAULT '',
        created_at TEXT DEFAULT '',
        last_seen_at TEXT DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS expenses(
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'default',
        date TEXT NOT NULL,
        amount DOUBLE PRECISION NOT NULL,
        category TEXT NOT NULL,
        subcategory TEXT DEFAULT '',
        note TEXT DEFAULT '',
        currency TEXT DEFAULT 'INR',
        payment_method TEXT DEFAULT '',
        tags TEXT DEFAULT '',
        created_at TEXT DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS income(
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'default',
        date TEXT NOT NULL,
        amount DOUBLE PRECISION NOT NULL,
        source TEXT NOT NULL,
        note TEXT DEFAULT '',
        currency TEXT DEFAULT 'INR',
        created_at TEXT DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS budgets(
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'default',
        category TEXT NOT NULL,
        month TEXT NOT NULL DEFAULT 'default',
        amount DOUBLE PRECISION NOT NULL,
        currency TEXT DEFAULT 'INR',
        created_at TEXT DEFAULT '',
        updated_at TEXT DEFAULT '',
        UNIQUE(user_id, category, month)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recurring_expenses(
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'default',
        name TEXT NOT NULL,
        amount DOUBLE PRECISION NOT NULL,
        category TEXT NOT NULL,
        subcategory TEXT DEFAULT '',
        frequency TEXT NOT NULL,
        next_due_date TEXT NOT NULL,
        payment_method TEXT DEFAULT '',
        note TEXT DEFAULT '',
        currency TEXT DEFAULT 'INR',
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_user_cat ON expenses(user_id, category)",
    "CREATE INDEX IF NOT EXISTS idx_income_user_date ON income(user_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_budgets_user_month ON budgets(user_id, month)",
    "CREATE INDEX IF NOT EXISTS idx_recurring_user_due ON recurring_expenses(user_id, active, next_due_date)",
)


async def _init_postgres() -> None:
    cfg = PostgresConfig.from_env()
    target_key = f"pg:{cfg.dsn}"
    lock = get_loop_lock(f"init:{target_key}")
    async with lock:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                for stmt in POSTGRES_SCHEMA_STATEMENTS:
                    await conn.execute(stmt)
        mark_db_initialized(target_key)


async def _init_sqlite(db_path: str | None = None) -> None:
    path = os.path.abspath(db_path) if db_path else get_db_path()
    target_key = f"sqlite:{path}"
    lock = get_loop_lock(f"init:{target_key}")
    async with lock:
        conn = await aiosqlite.connect(path, timeout=30.0)
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA synchronous=NORMAL")
            await conn.execute("PRAGMA foreign_keys=ON")

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users(
                    user_id TEXT PRIMARY KEY,
                    email TEXT DEFAULT '',
                    name TEXT DEFAULT '',
                    picture TEXT DEFAULT '',
                    created_at TEXT DEFAULT '',
                    last_seen_at TEXT DEFAULT ''
                )
                """
            )

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    currency TEXT DEFAULT 'INR',
                    payment_method TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    created_at TEXT DEFAULT ''
                )
                """
            )

            cur = await conn.execute("PRAGMA table_info(expenses)")
            existing_exp_cols = {row["name"] for row in await cur.fetchall()}
            exp_migrations = {
                "user_id": "ALTER TABLE expenses ADD COLUMN user_id TEXT NOT NULL DEFAULT 'default'",
                "currency": "ALTER TABLE expenses ADD COLUMN currency TEXT DEFAULT 'INR'",
                "payment_method": "ALTER TABLE expenses ADD COLUMN payment_method TEXT DEFAULT ''",
                "tags": "ALTER TABLE expenses ADD COLUMN tags TEXT DEFAULT ''",
                "created_at": "ALTER TABLE expenses ADD COLUMN created_at TEXT DEFAULT ''",
            }
            for col, stmt in exp_migrations.items():
                if col not in existing_exp_cols:
                    await conn.execute(stmt)

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS income(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    source TEXT NOT NULL,
                    note TEXT DEFAULT '',
                    currency TEXT DEFAULT 'INR',
                    created_at TEXT DEFAULT ''
                )
                """
            )
            cur = await conn.execute("PRAGMA table_info(income)")
            existing_inc_cols = {row["name"] for row in await cur.fetchall()}
            if "user_id" not in existing_inc_cols:
                await conn.execute(
                    "ALTER TABLE income ADD COLUMN user_id TEXT NOT NULL DEFAULT 'default'"
                )

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS budgets(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    category TEXT NOT NULL,
                    month TEXT NOT NULL DEFAULT 'default',
                    amount REAL NOT NULL,
                    currency TEXT DEFAULT 'INR',
                    created_at TEXT DEFAULT '',
                    updated_at TEXT DEFAULT '',
                    UNIQUE(user_id, category, month)
                )
                """
            )
            cur = await conn.execute("PRAGMA table_info(budgets)")
            existing_budget_cols = {row["name"] for row in await cur.fetchall()}
            if "user_id" not in existing_budget_cols:
                await conn.execute(
                    """
                    CREATE TABLE budgets_new(
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id TEXT NOT NULL DEFAULT 'default',
                        category TEXT NOT NULL,
                        month TEXT NOT NULL DEFAULT 'default',
                        amount REAL NOT NULL,
                        currency TEXT DEFAULT 'INR',
                        created_at TEXT DEFAULT '',
                        updated_at TEXT DEFAULT '',
                        UNIQUE(user_id, category, month)
                    )
                    """
                )
                await conn.execute(
                    """
                    INSERT INTO budgets_new(id, user_id, category, month, amount, currency, created_at, updated_at)
                    SELECT id, 'default', category, month, amount, currency, created_at, updated_at FROM budgets
                    """
                )
                await conn.execute("DROP TABLE budgets")
                await conn.execute("ALTER TABLE budgets_new RENAME TO budgets")

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS recurring_expenses(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    name TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    frequency TEXT NOT NULL,
                    next_due_date TEXT NOT NULL,
                    payment_method TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    currency TEXT DEFAULT 'INR',
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT DEFAULT ''
                )
                """
            )
            cur = await conn.execute("PRAGMA table_info(recurring_expenses)")
            existing_rec_cols = {row["name"] for row in await cur.fetchall()}
            if "user_id" not in existing_rec_cols:
                await conn.execute(
                    "ALTER TABLE recurring_expenses ADD COLUMN user_id TEXT NOT NULL DEFAULT 'default'"
                )

            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, date)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_expenses_user_cat ON expenses(user_id, category)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_income_user_date ON income(user_id, date)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_budgets_user_month ON budgets(user_id, month)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_recurring_user_due ON recurring_expenses(user_id, active, next_due_date)"
            )

            await conn.commit()
            mark_db_initialized(target_key)
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()


async def init_db(db_path: str | None = None) -> None:
    """Initialize PostgreSQL when DATABASE_URL is set, otherwise local SQLite."""
    if db_path is None and is_postgres_configured():
        await _init_postgres()
    else:
        await _init_sqlite(db_path)
