from typing import Any

from fastmcp import FastMCP

from expense_tracker.core.context import get_current_user, resolve_user_id
from expense_tracker.services import (
    analytics as analytics_svc,
    budgets as budgets_svc,
    categories as categories_svc,
    expenses as expenses_svc,
    income as income_svc,
    recurring as recurring_svc,
    users as users_svc,
)


def register_tools(mcp: FastMCP) -> None:
    """Register all Expense Tracker MCP tools onto the given FastMCP server."""

    # --- 0. Identity ---

    @mcp.tool()
    async def whoami() -> dict[str, Any]:
        """Return the currently authenticated user profile and isolation user_id."""
        user = get_current_user()
        profile = await users_svc.upsert_user_profile(user)
        return {
            "user_id": user.user_id,
            "email": user.email,
            "name": user.name,
            "authenticated": user.authenticated,
            "auth_mode": user.auth_mode,
            "profile": profile,
        }

    # --- 1. Expenses ---

    @mcp.tool()
    async def add_expense(
        date: str,
        amount: float,
        category: str,
        subcategory: str = "",
        note: str = "",
        currency: str = "INR",
        payment_method: str = "",
        tags: str = "",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a new expense entry to the database."""
        return await expenses_svc.add_expense(
            user_id=resolve_user_id(user_id),
            date=date,
            amount=amount,
            category=category,
            subcategory=subcategory,
            note=note,
            currency=currency,
            payment_method=payment_method,
            tags=tags,
        )

    @mcp.tool()
    async def bulk_add_expenses(
        expenses: list[dict[str, Any]],
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Add multiple expenses at once. Each item requires date, amount, and category, and optionally subcategory, note, currency, payment_method, tags."""
        return await expenses_svc.bulk_add_expenses(
            user_id=resolve_user_id(user_id),
            expenses=expenses,
        )

    @mcp.tool()
    async def get_expense(id: int, user_id: str | None = None) -> dict[str, Any]:
        """Get full details for a single expense by ID."""
        return await expenses_svc.get_expense(
            user_id=resolve_user_id(user_id),
            expense_id=id,
        )

    @mcp.tool()
    async def update_expense(
        id: int,
        date: str | None = None,
        amount: float | None = None,
        category: str | None = None,
        subcategory: str | None = None,
        note: str | None = None,
        currency: str | None = None,
        payment_method: str | None = None,
        tags: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Update one or more fields of an existing expense entry."""
        return await expenses_svc.update_expense(
            user_id=resolve_user_id(user_id),
            expense_id=id,
            date=date,
            amount=amount,
            category=category,
            subcategory=subcategory,
            note=note,
            currency=currency,
            payment_method=payment_method,
            tags=tags,
        )

    @mcp.tool()
    async def delete_expense(id: int, user_id: str | None = None) -> dict[str, Any]:
        """Delete an expense entry by ID."""
        return await expenses_svc.delete_expense(
            user_id=resolve_user_id(user_id),
            expense_id=id,
        )

    @mcp.tool()
    async def list_expenses(
        start_date: str | None = None,
        end_date: str | None = None,
        category: str | None = None,
        subcategory: str | None = None,
        payment_method: str | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List expense entries with optional date range, category, amount, payment method, and text search filters."""
        return await expenses_svc.list_expenses(
            user_id=resolve_user_id(user_id),
            start_date=start_date,
            end_date=end_date,
            category=category,
            subcategory=subcategory,
            payment_method=payment_method,
            min_amount=min_amount,
            max_amount=max_amount,
            search=search,
            limit=limit,
            offset=offset,
        )

    # --- 2. Income & Cashflow ---

    @mcp.tool()
    async def add_income(
        date: str,
        amount: float,
        source: str,
        note: str = "",
        currency: str = "INR",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an income entry (e.g., salary, freelance, dividend, refund, gift)."""
        return await income_svc.add_income(
            user_id=resolve_user_id(user_id),
            date=date,
            amount=amount,
            source=source,
            note=note,
            currency=currency,
        )

    @mcp.tool()
    async def list_income(
        start_date: str | None = None,
        end_date: str | None = None,
        source: str | None = None,
        limit: int = 50,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List income entries with optional date range and source filters."""
        return await income_svc.list_income(
            user_id=resolve_user_id(user_id),
            start_date=start_date,
            end_date=end_date,
            source=source,
            limit=limit,
        )

    @mcp.tool()
    async def delete_income(id: int, user_id: str | None = None) -> dict[str, Any]:
        """Delete an income entry by ID."""
        return await income_svc.delete_income(
            user_id=resolve_user_id(user_id),
            income_id=id,
        )

    @mcp.tool()
    async def get_cashflow(
        start_date: str,
        end_date: str,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Compute total income, total expenses, net savings, and savings rate for an inclusive date range."""
        return await income_svc.get_cashflow(
            user_id=resolve_user_id(user_id),
            start_date=start_date,
            end_date=end_date,
        )

    # --- 3. Budgets ---

    @mcp.tool()
    async def set_budget(
        category: str,
        amount: float,
        month: str = "default",
        currency: str = "INR",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Set or update a monthly budget for a category (or 'overall' for total monthly spending). Use month='default' for a recurring monthly budget, or 'YYYY-MM' for a specific month."""
        return await budgets_svc.set_budget(
            user_id=resolve_user_id(user_id),
            category=category,
            amount=amount,
            month=month,
            currency=currency,
        )

    @mcp.tool()
    async def list_budgets(
        month: str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List configured budgets, optionally filtered to 'default' or a specific 'YYYY-MM' month."""
        return await budgets_svc.list_budgets(
            user_id=resolve_user_id(user_id),
            month=month,
        )

    @mcp.tool()
    async def delete_budget(
        category: str,
        month: str = "default",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete a configured budget by category and month."""
        return await budgets_svc.delete_budget(
            user_id=resolve_user_id(user_id),
            category=category,
            month=month,
        )

    @mcp.tool()
    async def get_budget_status(
        month: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Check spending vs. budgets for a month (defaults to current month YYYY-MM), flagging warning (>=80%) and exceeded (>100%) categories."""
        return await budgets_svc.get_budget_status(
            user_id=resolve_user_id(user_id),
            month=month,
        )

    # --- 4. Recurring / Subscriptions ---

    @mcp.tool()
    async def add_recurring_expense(
        name: str,
        amount: float,
        category: str,
        frequency: str,
        next_due_date: str,
        subcategory: str = "",
        payment_method: str = "",
        note: str = "",
        currency: str = "INR",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a recurring expense or subscription (frequency: daily, weekly, monthly, yearly)."""
        return await recurring_svc.add_recurring_expense(
            user_id=resolve_user_id(user_id),
            name=name,
            amount=amount,
            category=category,
            frequency=frequency,
            next_due_date=next_due_date,
            subcategory=subcategory,
            payment_method=payment_method,
            note=note,
            currency=currency,
        )

    @mcp.tool()
    async def list_recurring_expenses(
        active_only: bool = True,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List recurring expenses/subscriptions."""
        return await recurring_svc.list_recurring_expenses(
            user_id=resolve_user_id(user_id),
            active_only=active_only,
        )

    @mcp.tool()
    async def toggle_recurring_expense(
        id: int,
        active: bool,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Pause (active=False) or resume (active=True) a recurring expense."""
        return await recurring_svc.toggle_recurring_expense(
            user_id=resolve_user_id(user_id),
            recurring_id=id,
            active=active,
        )

    @mcp.tool()
    async def delete_recurring_expense(
        id: int,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete a recurring expense by ID."""
        return await recurring_svc.delete_recurring_expense(
            user_id=resolve_user_id(user_id),
            recurring_id=id,
        )

    @mcp.tool()
    async def process_due_recurring(
        as_of_date: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Log all active recurring expenses whose next_due_date <= as_of_date (defaults to today) into expenses and advance their next_due_date."""
        return await recurring_svc.process_due_recurring(
            user_id=resolve_user_id(user_id),
            as_of_date=as_of_date,
        )

    # --- 5. Analytics & Reports ---

    @mcp.tool()
    async def summarize(
        start_date: str,
        end_date: str,
        category: str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Summarize expenses by category within an inclusive date range (count, total, avg, min, max)."""
        return await analytics_svc.summarize(
            user_id=resolve_user_id(user_id),
            start_date=start_date,
            end_date=end_date,
            category=category,
        )

    @mcp.tool()
    async def monthly_report(
        month: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Generate a comprehensive monthly financial report (totals, income, savings, category breakdown, top expenses, budget status, and MoM comparison). Defaults to current month YYYY-MM."""
        return await analytics_svc.monthly_report(
            user_id=resolve_user_id(user_id),
            month=month,
        )

    @mcp.tool()
    async def spending_trends(
        months: int = 6,
        category: str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return month-by-month spending totals for the last N months (optionally filtered by category)."""
        return await analytics_svc.spending_trends(
            user_id=resolve_user_id(user_id),
            months=months,
            category=category,
        )

    # --- 6. Categories & Import/Export ---

    @mcp.tool()
    async def list_categories() -> dict[str, list[str]]:
        """List all categories and their subcategories from categories.json."""
        return await categories_svc.list_categories()

    @mcp.tool()
    async def add_category(
        category: str,
        subcategories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Add a new category or append subcategories to an existing category in categories.json."""
        return await categories_svc.add_category(
            category=category,
            subcategories=subcategories,
        )

    @mcp.tool()
    async def export_expenses(
        start_date: str | None = None,
        end_date: str | None = None,
        format: str = "csv",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Export expenses (optionally filtered by date range) as CSV or JSON."""
        return await expenses_svc.export_expenses(
            user_id=resolve_user_id(user_id),
            start_date=start_date,
            end_date=end_date,
            fmt=format,
        )

    @mcp.tool()
    async def import_expenses_csv(
        csv_content: str,
        default_currency: str = "INR",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Import expenses from CSV text. Required columns: date, amount, category. Optional: subcategory, note, currency, payment_method, tags."""
        return await expenses_svc.import_expenses_csv(
            user_id=resolve_user_id(user_id),
            csv_content=csv_content,
            default_currency=default_currency,
        )
