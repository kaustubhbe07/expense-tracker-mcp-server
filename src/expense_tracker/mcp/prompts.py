from fastmcp import FastMCP

from expense_tracker.core.validators import current_month_str


def register_prompts(mcp: FastMCP) -> None:
    """Register all Expense Tracker MCP prompts onto the given FastMCP server."""

    @mcp.prompt()
    async def monthly_review(month: str = "", user_id: str = "") -> str:
        """Review monthly spending, savings rate, budget alerts, and 6-month trends."""
        target = month.strip() or current_month_str()
        uid_clause = f", user_id='{user_id.strip()}'" if user_id.strip() else ""
        return (
            f"Please conduct a thorough financial review for {target}:\n"
            f"1. Call `monthly_report(month='{target}'{uid_clause})` to get spending, income, savings rate, and top expenses.\n"
            f"2. Call `spending_trends(months=6{uid_clause})` to compare this month against the last 6 months.\n"
            f"3. Call `list_recurring_expenses({uid_clause.lstrip(', ')})` to check upcoming subscriptions.\n"
            "4. Present a clear summary with: Total Spent vs Income & Savings Rate, Budget Warnings/Exceeded categories, "
            "Top 3 spending categories, and 2-3 actionable recommendations."
        )

    @mcp.prompt()
    async def log_from_receipt(receipt_text: str) -> str:
        """Parse a receipt, bank SMS, or pasted list of purchases and log them as expenses."""
        return (
            "Parse the following receipt/transaction text and log the expense(s):\n"
            "1. Read `expense://categories` to pick the most accurate category and subcategory.\n"
            "2. Extract date (default to today if missing), amount, category, subcategory, payment_method, and a concise note.\n"
            "3. Use `add_expense` for a single item or `bulk_add_expenses` for multiple items.\n"
            "4. Confirm the saved entries and show their IDs.\n\n"
            f"Receipt/Text:\n{receipt_text}"
        )

    @mcp.prompt()
    async def budget_planner() -> str:
        """Analyze recent spending and recommend monthly category budgets."""
        return (
            "Help me set up realistic monthly budgets:\n"
            "1. Call `spending_trends(months=3)` and `summarize` for the last 90 days to see my actual spending habits.\n"
            "2. Call `list_budgets()` to see any budgets I already have.\n"
            "3. Propose monthly limits per category and an overall monthly budget, then ask me to confirm before calling `set_budget`."
        )
