import json

from fastmcp import FastMCP

from expense_tracker.core.context import resolve_user_id
from expense_tracker.services import (
    analytics as analytics_svc,
    categories as categories_svc,
    expenses as expenses_svc,
)


def register_resources(mcp: FastMCP) -> None:
    """Register all Expense Tracker MCP resources onto the given FastMCP server."""

    @mcp.resource("expense://categories", mime_type="application/json")
    async def categories() -> str:
        """Available expense categories and subcategories."""
        return await categories_svc.get_categories_raw()

    @mcp.resource("expense://summary/current-month", mime_type="application/json")
    async def current_month_summary_resource() -> str:
        """Live JSON report for the current month including spending, income, and budget status."""
        uid = resolve_user_id()
        return json.dumps(await analytics_svc.monthly_report(user_id=uid), indent=2)

    @mcp.resource("expense://recent", mime_type="application/json")
    async def recent_expenses_resource() -> str:
        """The 15 most recent expense entries for the current user."""
        uid = resolve_user_id()
        rows = await expenses_svc.list_expenses(user_id=uid, limit=15)
        return json.dumps(rows, indent=2)

    @mcp.resource("expense://users/{user_id}/summary/current-month", mime_type="application/json")
    async def user_month_summary_resource(user_id: str) -> str:
        """Live JSON report for the current month scoped to a specific user_id."""
        uid = resolve_user_id(user_id)
        return json.dumps(await analytics_svc.monthly_report(user_id=uid), indent=2)

    @mcp.resource("expense://users/{user_id}/recent", mime_type="application/json")
    async def user_recent_expenses_resource(user_id: str) -> str:
        """The 15 most recent expense entries scoped to a specific user_id."""
        uid = resolve_user_id(user_id)
        rows = await expenses_svc.list_expenses(user_id=uid, limit=15)
        return json.dumps(rows, indent=2)
