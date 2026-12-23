import asyncio
from contextlib import asynccontextmanager, closing
from decimal import Decimal
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastmcp import Client
from fastmcp.server.auth import AccessToken
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser

from expense_tracker.config import GoogleAuthConfig, PostgresConfig, ServerConfig, is_postgres_configured
from expense_tracker.core.auth import is_auth_enabled, set_auth_enabled
from expense_tracker.db import clear_db_initialized, init_db, to_pg_placeholders
from expense_tracker.db.migrate_to_postgres import migrate_sqlite_to_postgres
from expense_tracker.mcp.server import create_server


class TestExpenseTrackerMCP(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="expense_mcp_test_")
        self.test_db = os.path.join(self.tmpdir, "test_expenses.db")
        self.test_cats = os.path.join(self.tmpdir, "categories.json")
        set_auth_enabled(False)
        self.server = create_server()

        shutil.copyfile(
            os.path.join(os.path.dirname(os.path.dirname(__file__)), "categories.json"),
            self.test_cats,
        )

        # Create a legacy-schema DB (without user_id) to verify safe migration
        with closing(sqlite3.connect(self.test_db)) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE expenses(
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        date TEXT NOT NULL,
                        amount REAL NOT NULL,
                        category TEXT NOT NULL,
                        subcategory TEXT DEFAULT '',
                        note TEXT DEFAULT ''
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE budgets(
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        month TEXT NOT NULL DEFAULT 'default',
                        amount REAL NOT NULL,
                        currency TEXT DEFAULT 'INR',
                        created_at TEXT DEFAULT '',
                        updated_at TEXT DEFAULT '',
                        UNIQUE(category, month)
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO expenses(date, amount, category, subcategory, note) VALUES (?,?,?,?,?)",
                    ("2026-11-15", 1000.0, "food", "groceries", "Legacy row"),
                )
                conn.execute(
                    "INSERT INTO budgets(category, month, amount) VALUES (?,?,?)",
                    ("food", "default", 5000.0),
                )

        self._orig_db = os.environ.get("EXPENSE_DB_PATH")
        self._orig_cats = os.environ.get("EXPENSE_CATEGORIES_PATH")
        self._orig_allowed = os.environ.get("ALLOWED_USER_EMAILS")
        self._orig_pg_url = os.environ.get("DATABASE_URL")
        os.environ["EXPENSE_DB_PATH"] = self.test_db
        os.environ["EXPENSE_CATEGORIES_PATH"] = self.test_cats
        os.environ.pop("ALLOWED_USER_EMAILS", None)
        os.environ.pop("DATABASE_URL", None)
        clear_db_initialized(self.test_db)

    def tearDown(self) -> None:
        set_auth_enabled(False)
        if self._orig_db is None:
            os.environ.pop("EXPENSE_DB_PATH", None)
        else:
            os.environ["EXPENSE_DB_PATH"] = self._orig_db

        if self._orig_cats is None:
            os.environ.pop("EXPENSE_CATEGORIES_PATH", None)
        else:
            os.environ["EXPENSE_CATEGORIES_PATH"] = self._orig_cats

        if self._orig_allowed is None:
            os.environ.pop("ALLOWED_USER_EMAILS", None)
        else:
            os.environ["ALLOWED_USER_EMAILS"] = self._orig_allowed

        if self._orig_pg_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self._orig_pg_url

        clear_db_initialized()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    @staticmethod
    def _parse_result(res) -> object:
        if hasattr(res, "data") and res.data is not None:
            return res.data
        text = res.content[0].text
        return json.loads(text)

    def test_end_to_end_mcp(self) -> None:
        async def run_flow() -> None:
            await init_db(self.test_db)

            async with Client(self.server) as client:
                # 1. Verify legacy rows survived migration under 'default' user
                listed = self._parse_result(await client.call_tool("list_expenses", {}))
                self.assertEqual(len(listed), 1)
                self.assertEqual(listed[0]["note"], "Legacy row")
                self.assertEqual(listed[0]["user_id"], "default")
                self.assertEqual(listed[0]["currency"], "INR")

                migrated_budgets = self._parse_result(await client.call_tool("list_budgets", {}))
                self.assertEqual(len(migrated_budgets), 1)
                self.assertEqual(migrated_budgets[0]["user_id"], "default")

                # 2. Add, get, update expense
                added = self._parse_result(
                    await client.call_tool(
                        "add_expense",
                        {
                            "date": "2026-12-10",
                            "amount": 450.5,
                            "category": "food",
                            "subcategory": "dining_out",
                            "note": "Dinner",
                            "payment_method": "UPI",
                            "tags": "friends",
                        },
                    )
                )
                self.assertEqual(added["status"], "ok")
                exp_id = added["id"]

                fetched = self._parse_result(await client.call_tool("get_expense", {"id": exp_id}))
                self.assertEqual(fetched["amount"], 450.5)
                self.assertEqual(fetched["payment_method"], "UPI")

                updated = self._parse_result(
                    await client.call_tool(
                        "update_expense", {"id": exp_id, "amount": 500.0, "note": "Team Dinner"}
                    )
                )
                self.assertEqual(updated["expense"]["amount"], 500.0)
                self.assertEqual(updated["expense"]["note"], "Team Dinner")

                # 3. Bulk add + search filter
                bulk = self._parse_result(
                    await client.call_tool(
                        "bulk_add_expenses",
                        {
                            "expenses": [
                                {
                                    "date": "2026-12-11",
                                    "amount": 200.0,
                                    "category": "transport",
                                    "note": "Metro",
                                },
                                {
                                    "date": "2026-12-12",
                                    "amount": 1500.0,
                                    "category": "shopping",
                                    "note": "Shoes",
                                },
                            ]
                        },
                    )
                )
                self.assertEqual(bulk["inserted_count"], 2)

                filtered = self._parse_result(
                    await client.call_tool("list_expenses", {"search": "Metro", "min_amount": 100})
                )
                self.assertEqual(len(filtered), 1)
                self.assertEqual(filtered[0]["category"], "transport")

                # 4. Income & Cashflow
                inc = self._parse_result(
                    await client.call_tool(
                        "add_income",
                        {
                            "date": "2026-12-01",
                            "amount": 10000.0,
                            "source": "salary",
                            "note": "Dec pay",
                        },
                    )
                )
                self.assertEqual(inc["status"], "ok")

                cashflow = self._parse_result(
                    await client.call_tool(
                        "get_cashflow", {"start_date": "2026-12-01", "end_date": "2026-12-31"}
                    )
                )
                self.assertEqual(cashflow["total_income"], 10000.0)
                self.assertEqual(cashflow["total_expenses"], 2200.0)
                self.assertEqual(cashflow["net_savings"], 7800.0)

                # 5. Budgets (ok, warning, exceeded, overall)
                await client.call_tool(
                    "set_budget", {"category": "food", "amount": 600.0, "month": "default"}
                )
                await client.call_tool(
                    "set_budget", {"category": "shopping", "amount": 1000.0, "month": "2026-12"}
                )
                await client.call_tool(
                    "set_budget", {"category": "overall", "amount": 5000.0, "month": "default"}
                )

                b_status = self._parse_result(
                    await client.call_tool("get_budget_status", {"month": "2026-12"})
                )
                by_cat = {b["category"]: b for b in b_status["budgets"]}
                self.assertEqual(by_cat["food"]["status"], "warning")
                self.assertEqual(by_cat["shopping"]["status"], "exceeded")
                self.assertEqual(by_cat["overall"]["status"], "ok")

                # 6. Recurring expenses & processing
                rec = self._parse_result(
                    await client.call_tool(
                        "add_recurring_expense",
                        {
                            "name": "Cloud Storage",
                            "amount": 199.0,
                            "category": "subscriptions",
                            "subcategory": "storage_backup",
                            "frequency": "monthly",
                            "next_due_date": "2026-12-15",
                        },
                    )
                )
                rec_id = rec["id"]

                processed = self._parse_result(
                    await client.call_tool("process_due_recurring", {"as_of_date": "2026-12-20"})
                )
                self.assertEqual(processed["logged_count"], 1)
                self.assertEqual(processed["logged"][0]["amount"], 199.0)

                rec_list = self._parse_result(await client.call_tool("list_recurring_expenses", {}))
                self.assertEqual(rec_list[0]["next_due_date"], "2027-01-15")

                await client.call_tool("toggle_recurring_expense", {"id": rec_id, "active": False})
                await client.call_tool("delete_recurring_expense", {"id": rec_id})

                # 7. Analytics: summarize, monthly_report, spending_trends
                summary = self._parse_result(
                    await client.call_tool(
                        "summarize", {"start_date": "2026-12-01", "end_date": "2026-12-31"}
                    )
                )
                self.assertGreaterEqual(len(summary), 3)

                report = self._parse_result(
                    await client.call_tool("monthly_report", {"month": "2026-12"})
                )
                self.assertEqual(report["totals"]["total_expenses"], 2399.0)
                self.assertEqual(report["totals"]["previous_month_expenses"], 1000.0)
                self.assertEqual(report["totals"]["month_over_month_change_percent"], 139.9)

                trends = self._parse_result(
                    await client.call_tool("spending_trends", {"months": 3})
                )
                self.assertEqual(len(trends), 3)

                # 8. Categories + CSV Export/Import
                cat_res = self._parse_result(
                    await client.call_tool(
                        "add_category", {"category": "hobbies", "subcategories": ["photography"]}
                    )
                )
                self.assertIn("photography", cat_res["subcategories"])

                exported = self._parse_result(
                    await client.call_tool("export_expenses", {"format": "csv"})
                )
                self.assertGreaterEqual(exported["count"], 4)
                self.assertIn("Team Dinner", exported["content"])

                imported = self._parse_result(
                    await client.call_tool(
                        "import_expenses_csv",
                        {"csv_content": "date,amount,category,note\n2026-12-18,75,food,Coffee\n"},
                    )
                )
                self.assertEqual(imported["inserted_count"], 1)

                # 9. Delete cleanup checks
                await client.call_tool("delete_expense", {"id": exp_id})
                await client.call_tool("delete_income", {"id": inc["id"]})
                await client.call_tool("delete_budget", {"category": "food", "month": "default"})

                # 10. Resources & Prompts
                resources = await client.list_resources()
                uris = {str(r.uri) for r in resources}
                self.assertIn("expense://categories", uris)
                self.assertIn("expense://summary/current-month", uris)
                self.assertIn("expense://recent", uris)

                recent_res = await client.read_resource("expense://recent")
                recent_data = json.loads(recent_res[0].text)
                self.assertGreaterEqual(len(recent_data), 1)

                prompts = await client.list_prompts()
                prompt_names = {p.name for p in prompts}
                self.assertEqual(
                    prompt_names, {"monthly_review", "log_from_receipt", "budget_planner"}
                )

                prompt_msg = await client.get_prompt("monthly_review", {"month": "2026-12"})
                self.assertIn("2026-12", prompt_msg.messages[0].content.text)

        asyncio.run(run_flow())

    def test_parallel_multi_user_isolation_and_concurrency(self) -> None:
        async def run_parallel() -> None:
            await init_db(self.test_db)

            async with Client(self.server) as client:
                # Launch 30 concurrent expense writes across 3 users + budgets + income + categories in parallel
                users = ["alice", "bob", "charlie"]
                tasks = []
                for uid in users:
                    for i in range(10):
                        tasks.append(
                            client.call_tool(
                                "add_expense",
                                {
                                    "user_id": uid,
                                    "date": f"2026-12-{10 + i:02d}",
                                    "amount": 100.0 * (users.index(uid) + 1),
                                    "category": "food",
                                    "note": f"{uid}-item-{i}",
                                },
                            )
                        )
                    tasks.append(
                        client.call_tool(
                            "set_budget",
                            {
                                "user_id": uid,
                                "category": "food",
                                "amount": 2500.0 * (users.index(uid) + 1),
                                "month": "default",
                            },
                        )
                    )
                    tasks.append(
                        client.call_tool(
                            "add_income",
                            {
                                "user_id": uid,
                                "date": "2026-12-01",
                                "amount": 50000.0 * (users.index(uid) + 1),
                                "source": "salary",
                            },
                        )
                    )

                # Also add two different categories concurrently to test atomic JSON locking
                tasks.append(
                    client.call_tool(
                        "add_category", {"category": "gaming", "subcategories": ["steam"]}
                    )
                )
                tasks.append(
                    client.call_tool(
                        "add_category", {"category": "music", "subcategories": ["vinyl"]}
                    )
                )

                results = await asyncio.gather(*tasks)
                self.assertEqual(len(results), 38)

                # Verify strict isolation per user in parallel reads
                alice_report, bob_report, charlie_report = await asyncio.gather(
                    client.call_tool("monthly_report", {"month": "2026-12", "user_id": "alice"}),
                    client.call_tool("monthly_report", {"month": "2026-12", "user_id": "bob"}),
                    client.call_tool("monthly_report", {"month": "2026-12", "user_id": "charlie"}),
                )
                alice_r = self._parse_result(alice_report)
                bob_r = self._parse_result(bob_report)
                charlie_r = self._parse_result(charlie_report)

                self.assertEqual(alice_r["totals"]["total_expenses"], 1000.0)
                self.assertEqual(alice_r["totals"]["total_income"], 50000.0)
                self.assertEqual(bob_r["totals"]["total_expenses"], 2000.0)
                self.assertEqual(bob_r["totals"]["total_income"], 100000.0)
                self.assertEqual(charlie_r["totals"]["total_expenses"], 3000.0)
                self.assertEqual(charlie_r["totals"]["total_income"], 150000.0)

                # Cross-user protection: Bob cannot read or delete Alice's expense
                alice_expenses = self._parse_result(
                    await client.call_tool("list_expenses", {"user_id": "alice"})
                )
                self.assertEqual(len(alice_expenses), 10)
                alice_first_id = alice_expenses[0]["id"]

                with self.assertRaises(Exception):
                    await client.call_tool(
                        "get_expense", {"id": alice_first_id, "user_id": "bob"}
                    )
                with self.assertRaises(Exception):
                    await client.call_tool(
                        "delete_expense", {"id": alice_first_id, "user_id": "bob"}
                    )

                # Concurrent process_due_recurring for the same user must log only ONCE
                await client.call_tool(
                    "add_recurring_expense",
                    {
                        "user_id": "alice",
                        "name": "Concurrent Sub",
                        "amount": 500.0,
                        "category": "subscriptions",
                        "frequency": "monthly",
                        "next_due_date": "2026-12-20",
                    },
                )
                p1, p2, p3 = await asyncio.gather(
                    client.call_tool(
                        "process_due_recurring", {"as_of_date": "2026-12-23", "user_id": "alice"}
                    ),
                    client.call_tool(
                        "process_due_recurring", {"as_of_date": "2026-12-23", "user_id": "alice"}
                    ),
                    client.call_tool(
                        "process_due_recurring", {"as_of_date": "2026-12-23", "user_id": "alice"}
                    ),
                )
                total_logged = sum(
                    self._parse_result(p)["logged_count"] for p in (p1, p2, p3)
                )
                self.assertEqual(total_logged, 1)

                # Verify both concurrent categories survived atomic save
                cats = self._parse_result(await client.call_tool("list_categories", {}))
                self.assertIn("gaming", cats)
                self.assertIn("music", cats)

                # Verify user-scoped resource template
                bob_res = await client.read_resource("expense://users/bob/summary/current-month")
                bob_res_data = json.loads(bob_res[0].text)
                self.assertEqual(bob_res_data["user_id"], "bob")

        asyncio.run(run_parallel())

    def test_google_oauth_configuration_and_user_isolation(self) -> None:
        async def run_oauth_tests() -> None:
            await init_db(self.test_db)

            oauth_server = create_server(
                server_config=ServerConfig(transport="streamable-http", host="127.0.0.1", port=8000),
                auth_config=GoogleAuthConfig(
                    client_id="12345.apps.googleusercontent.com",
                    client_secret="test-secret",
                    base_url="https://expenses.example.com",
                ),
            )
            self.assertTrue(is_auth_enabled())
            self.assertIsNotNone(oauth_server.auth)
            routes = {getattr(r, "path", None) for r in oauth_server.http_app().routes}
            self.assertIn("/.well-known/oauth-authorization-server", routes)
            self.assertIn("/auth/callback", routes)

            async with Client(oauth_server) as client:
                # 1. Unauthenticated requests must fail closed when Google OAuth is active
                with self.assertRaises(Exception):
                    await client.call_tool("whoami", {})

                # 2. Authenticate as Google User Alice (sub=1001)
                alice_token = AccessToken(
                    token="tok-alice",
                    client_id="1001",
                    subject="1001",
                    scopes=["openid", "email", "profile"],
                    claims={
                        "sub": "1001",
                        "email": "alice@gmail.com",
                        "email_verified": True,
                        "name": "Alice",
                    },
                )
                reset_tok = auth_context_var.set(AuthenticatedUser(alice_token))
                try:
                    who_alice = self._parse_result(await client.call_tool("whoami", {}))
                    self.assertEqual(who_alice["user_id"], "google:1001")
                    self.assertEqual(who_alice["email"], "alice@gmail.com")
                    self.assertTrue(who_alice["authenticated"])

                    await client.call_tool(
                        "add_expense",
                        {
                            "date": "2026-12-20",
                            "amount": 400.0,
                            "category": "food",
                            "note": "Alice lunch",
                        },
                    )
                finally:
                    auth_context_var.reset(reset_tok)

                # 3. Authenticate as Google User Bob (sub=2002) and ensure strict isolation
                bob_token = AccessToken(
                    token="tok-bob",
                    client_id="2002",
                    subject="2002",
                    scopes=["openid", "email", "profile"],
                    claims={
                        "sub": "2002",
                        "email": "bob@gmail.com",
                        "email_verified": True,
                        "name": "Bob",
                    },
                )
                reset_tok = auth_context_var.set(AuthenticatedUser(bob_token))
                try:
                    who_bob = self._parse_result(await client.call_tool("whoami", {}))
                    self.assertEqual(who_bob["user_id"], "google:2002")

                    bob_list = self._parse_result(await client.call_tool("list_expenses", {}))
                    self.assertEqual(bob_list, [])

                    # Passing Alice's user_id explicitly must be rejected
                    with self.assertRaises(Exception):
                        await client.call_tool("list_expenses", {"user_id": "google:1001"})
                finally:
                    auth_context_var.reset(reset_tok)

                # 4. Enforce ALLOWED_USER_EMAILS allowlist
                os.environ["ALLOWED_USER_EMAILS"] = "alice@gmail.com"
                reset_tok = auth_context_var.set(AuthenticatedUser(bob_token))
                try:
                    with self.assertRaises(Exception):
                        await client.call_tool("whoami", {})
                finally:
                    auth_context_var.reset(reset_tok)

                reset_tok = auth_context_var.set(AuthenticatedUser(alice_token))
                try:
                    allowed_res = self._parse_result(await client.call_tool("whoami", {}))
                    self.assertEqual(allowed_res["user_id"], "google:1001")
                finally:
                    auth_context_var.reset(reset_tok)

        asyncio.run(run_oauth_tests())

    def test_postgres_adapter_placeholders_and_migration(self) -> None:
        # 1. Placeholder translation preserves '?' inside single-quoted literals
        sql = "SELECT * FROM expenses WHERE note = 'what?' AND user_id = ? AND amount > ?"
        self.assertEqual(
            to_pg_placeholders(sql),
            "SELECT * FROM expenses WHERE note = 'what?' AND user_id = $1 AND amount > $2",
        )

        # 2. PostgresConfig & PgBouncer statement cache auto-disable
        os.environ["DATABASE_URL"] = "postgresql://user:pass@ep-cool.neon.tech/neondb?pgbouncer=true"
        self.assertTrue(is_postgres_configured())
        cfg = PostgresConfig.from_env()
        self.assertEqual(cfg.statement_cache_size, 0)

        # 3. Exercise the full Postgres DbSession path & SQLite->Postgres migration using an in-memory SQLite fake pool
        recorded_pg_sql: list[str] = []

        class _FakePgConn:
            def __init__(self, mem_conn: sqlite3.Connection) -> None:
                self._mem = mem_conn

            @asynccontextmanager
            async def transaction(self):
                try:
                    yield
                    self._mem.commit()
                except Exception:
                    self._mem.rollback()
                    raise

            @staticmethod
            def _to_sqlite(pg_sql: str) -> str:
                import re

                # Strip Postgres-only clauses for fake execution while verifying they were emitted
                s = pg_sql.replace(" FOR UPDATE", "")
                s = re.sub(r"\$\d+", "?", s)
                return s

            async def execute(self, pg_sql: str, *args):
                recorded_pg_sql.append(pg_sql)
                if "setval(" in pg_sql:
                    return
                if "SERIAL PRIMARY KEY" in pg_sql:
                    pg_sql = pg_sql.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
                    pg_sql = pg_sql.replace("DOUBLE PRECISION", "REAL")
                self._mem.execute(self._to_sqlite(pg_sql), args)

            async def fetchrow(self, pg_sql: str, *args):
                recorded_pg_sql.append(pg_sql)
                cur = self._mem.execute(self._to_sqlite(pg_sql), args)
                return cur.fetchone()

            async def fetch(self, pg_sql: str, *args):
                recorded_pg_sql.append(pg_sql)
                cur = self._mem.execute(self._to_sqlite(pg_sql), args)
                return cur.fetchall()

        class _FakePgPool:
            def __init__(self) -> None:
                self._mem = sqlite3.connect(":memory:")
                self._mem.row_factory = sqlite3.Row

            @asynccontextmanager
            async def acquire(self):
                yield _FakePgConn(self._mem)

            def close(self):
                self._mem.close()

        fake_pool = _FakePgPool()

        async def _fake_get_pg_pool():
            return fake_pool

        async def run_pg_tests() -> None:
            with patch("expense_tracker.db.connection.get_pg_pool", side_effect=_fake_get_pg_pool), patch(
                "expense_tracker.db.migrations.get_pg_pool", side_effect=_fake_get_pg_pool
            ):
                clear_db_initialized()
                # Run SQLite -> Postgres migration from self.test_db
                counts = await migrate_sqlite_to_postgres(
                    self.test_db, target_user_id="google:999"
                )
                self.assertEqual(counts["expenses"], 1)
                self.assertEqual(counts["budgets"], 1)
                self.assertTrue(any("setval(" in s for s in recorded_pg_sql))

                # Call MCP tools through the Postgres pool path
                async with Client(self.server) as client:
                    added = self._parse_result(
                        await client.call_tool(
                            "add_expense",
                            {
                                "user_id": "google:999",
                                "date": "2026-12-22",
                                "amount": 250.25,
                                "category": "food",
                                "note": "Postgres test",
                            },
                        )
                    )
                    self.assertEqual(added["status"], "ok")

                    summary = self._parse_result(
                        await client.call_tool(
                            "summarize",
                            {
                                "user_id": "google:999",
                                "start_date": "2026-12-01",
                                "end_date": "2026-12-31",
                            },
                        )
                    )
                    self.assertEqual(summary[0]["total_amount"], 250.25)

                    # Verify FOR UPDATE was emitted for process_due_recurring on Postgres
                    await client.call_tool(
                        "process_due_recurring",
                        {"user_id": "google:999", "as_of_date": "2026-12-23"},
                    )
                    self.assertTrue(any("FOR UPDATE" in s for s in recorded_pg_sql))

                # Decimal normalization check
                from expense_tracker.db.connection import normalize_row

                self.assertEqual(normalize_row({"total": Decimal("12.34")})["total"], 12.34)

        try:
            asyncio.run(run_pg_tests())
        finally:
            fake_pool.close()


if __name__ == "__main__":
    unittest.main()
