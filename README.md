# Expense Tracker MCP Server

An **async, parallel, multi-user** personal finance & expense tracker MCP server built with **FastMCP**, **PostgreSQL (`asyncpg` connection pool)** + local **SQLite (`aiosqlite` WAL)** fallback, and **Google OAuth** — ready for both local **Claude Desktop** (`stdio`) and **FastMCP Cloud** deployments with **Claude Desktop / Mobile Custom Connectors**.

## Architecture & Features

- **Hosted PostgreSQL + Local SQLite**:
  - Set `DATABASE_URL=postgresql://...` (Neon, Supabase, Railway, RDS, etc.) to run on an async `asyncpg` connection pool with automatic SSL/PgBouncer support, `SELECT ... FOR UPDATE` row locking, and `INSERT/UPDATE/DELETE ... RETURNING *`.
  - Leave `DATABASE_URL` unset for zero-config local `expenses.db` (SQLite WAL mode).
  - Transfer existing `expenses.db` rows to PostgreSQL with one command (`python -m expense_tracker.db.migrate_to_postgres`).
- **Google OAuth Multi-User Isolation**:
  - Uses FastMCP's `GoogleProvider` (`openid`, `email`, `profile`) when `OAUTH_BASE_URL` or HTTP transport is configured with `GOOGLE_OAUTH_CLIENT_ID`.
  - Each signed-in Google user gets a verified, immutable `user_id` (`google:<sub_id>`), persisted in the `users` table and viewable via `whoami`.
  - Requests fail closed if unauthenticated, cross-user `user_id` parameters are rejected, and `ALLOWED_USER_EMAILS` lets you restrict access to specific Google accounts.
- **Non-Blocking Async & Parallel Execution**:
  - Every MCP tool, resource, and prompt is `async def` with `asyncio.gather` for concurrent queries.
  - `process_due_recurring` serializes safely (`FOR UPDATE` in PostgreSQL / `BEGIN IMMEDIATE` in SQLite) to prevent double-logging under parallel requests.
  - `categories.json` updates use per-loop `asyncio.Lock` and atomic `os.replace` writes.
- **Full Expense Tracker Capabilities**:
  - **Identity**: `whoami`
  - **Expenses**: `add_expense`, `bulk_add_expenses`, `get_expense`, `update_expense`, `delete_expense`, `list_expenses`
  - **Income & Cashflow**: `add_income`, `list_income`, `delete_income`, `get_cashflow`
  - **Budgets**: `set_budget`, `list_budgets`, `delete_budget`, `get_budget_status`
  - **Recurring / Subscriptions**: `add_recurring_expense`, `list_recurring_expenses`, `toggle_recurring_expense`, `delete_recurring_expense`, `process_due_recurring`
  - **Analytics**: `summarize`, `monthly_report`, `spending_trends`
  - **Categories & Data**: `list_categories`, `add_category`, `export_expenses`, `import_expenses_csv`
  - **Resources & Prompts**: `expense://categories`, `expense://summary/current-month`, `expense://recent`, `expense://users/{user_id}/summary/current-month`, `expense://users/{user_id}/recent`, `monthly_review`, `log_from_receipt`, `budget_planner`

## FastMCP Cloud + Hosted PostgreSQL + Google OAuth Setup

1. **Provision Hosted PostgreSQL** (e.g., [Neon](https://neon.tech) or [Supabase](https://supabase.com)) and copy your `postgresql://...` connection string.
2. **(Optional) Transfer Existing Local Data**:
   ```powershell
   $env:DATABASE_URL = "postgresql://user:pass@host/dbname?sslmode=require"
   # Optionally remap local 'default' rows to your Google user_id (e.g., google:<sub_id>):
   uv run python -m expense_tracker.db.migrate_to_postgres
   ```
3. **Create Google OAuth Web Client** in Google Cloud Console:
   - **Authorized JavaScript origins**: `https://<your-app>.fastmcp.app`
   - **Authorized redirect URI**: `https://<your-app>.fastmcp.app/auth/callback`
4. **Set Environment Variables on FastMCP Cloud**:
   - `DATABASE_URL=postgresql://user:pass@host/dbname?sslmode=require`
   - `GOOGLE_OAUTH_CLIENT_ID=...apps.googleusercontent.com`
   - `GOOGLE_OAUTH_CLIENT_SECRET=...`
   - `OAUTH_BASE_URL=https://<your-app>.fastmcp.app`
   - `OAUTH_JWT_SIGNING_KEY=<long-random-secret>`
   - *(Optional)* `ALLOWED_USER_EMAILS=you@gmail.com,teammate@gmail.com`
   - *(Optional)* `PG_POOL_MIN_SIZE=1`, `PG_POOL_MAX_SIZE=10`
5. **Connect from Claude Desktop / Claude Mobile**:
   - Open **Settings → Connectors → Add custom connector** and paste `https://<your-app>.fastmcp.app/mcp`.
   - Click **Connect** and sign in with Google — each user gets their own isolated ledger synced across Desktop, Web, and Mobile.

## Local Claude Desktop Setup (`stdio`, single-user)

Open `%APPDATA%\Claude\claude_desktop_config.json` and add:

```json
{
  "mcpServers": {
    "expense-tracker": {
      "command": "uv",
      "args": [
        "--directory",
        "D:\\Desktop\\expense-tracker-mcp-server",
        "run",
        "main.py"
      ]
    }
  }
}
```

## Running Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```
