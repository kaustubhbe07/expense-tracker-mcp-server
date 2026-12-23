import asyncio
from typing import Any

from expense_tracker.core.validators import (
    current_month_str,
    month_bounds,
    previous_month_str,
    validate_date,
    validate_month,
)
from expense_tracker.db import fetch_all, fetch_one
from expense_tracker.services.budgets import get_budget_status


async def summarize(
    user_id: str,
    start_date: str,
    end_date: str,
    category: str | None = None,
) -> list[dict[str, Any]]:
    s = validate_date(start_date)
    e = validate_date(end_date)

    query = """
        SELECT
            category,
            COUNT(*) AS count,
            CAST(ROUND(CAST(SUM(amount) AS NUMERIC), 2) AS DOUBLE PRECISION) AS total_amount,
            CAST(ROUND(CAST(AVG(amount) AS NUMERIC), 2) AS DOUBLE PRECISION) AS avg_amount,
            CAST(ROUND(CAST(MIN(amount) AS NUMERIC), 2) AS DOUBLE PRECISION) AS min_amount,
            CAST(ROUND(CAST(MAX(amount) AS NUMERIC), 2) AS DOUBLE PRECISION) AS max_amount
        FROM expenses
        WHERE user_id = ? AND date BETWEEN ? AND ?
    """
    params: list[Any] = [user_id, s, e]
    if category:
        query += " AND LOWER(category) = LOWER(?)"
        params.append(category.strip())
    query += " GROUP BY category ORDER BY total_amount DESC, category ASC"

    return await fetch_all(query, params)


async def monthly_report(
    user_id: str,
    month: str | None = None,
) -> dict[str, Any]:
    target_month = validate_month(month) if month else current_month_str()
    if target_month == "default":
        target_month = current_month_str()
    start_date, end_date = month_bounds(target_month)
    prev_month = previous_month_str(target_month)
    prev_start, prev_end = month_bounds(prev_month)

    exp_summary, prev_exp, inc_summary, cat_rows, top_expenses, budget_info = await asyncio.gather(
        fetch_one(
            """
            SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total
            FROM expenses
            WHERE user_id = ? AND date BETWEEN ? AND ?
            """,
            (user_id, start_date, end_date),
        ),
        fetch_one(
            """
            SELECT COALESCE(SUM(amount), 0) AS total
            FROM expenses
            WHERE user_id = ? AND date BETWEEN ? AND ?
            """,
            (user_id, prev_start, prev_end),
        ),
        fetch_one(
            """
            SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total
            FROM income
            WHERE user_id = ? AND date BETWEEN ? AND ?
            """,
            (user_id, start_date, end_date),
        ),
        fetch_all(
            """
            SELECT category, COUNT(*) AS count, SUM(amount) AS total_amount
            FROM expenses
            WHERE user_id = ? AND date BETWEEN ? AND ?
            GROUP BY category
            ORDER BY total_amount DESC
            """,
            (user_id, start_date, end_date),
        ),
        fetch_all(
            """
            SELECT id, date, amount, category, subcategory, note, currency
            FROM expenses
            WHERE user_id = ? AND date BETWEEN ? AND ?
            ORDER BY amount DESC
            LIMIT 5
            """,
            (user_id, start_date, end_date),
        ),
        get_budget_status(user_id=user_id, month=target_month),
    )

    total_expenses = round(float(exp_summary["total"]), 2) if exp_summary else 0.0
    expense_count = int(exp_summary["count"]) if exp_summary else 0
    prev_total = round(float(prev_exp["total"]), 2) if prev_exp else 0.0
    total_income = round(float(inc_summary["total"]), 2) if inc_summary else 0.0

    categories_breakdown = []
    for r in cat_rows:
        amt = round(float(r["total_amount"]), 2)
        pct = round((amt / total_expenses) * 100, 1) if total_expenses > 0 else 0.0
        categories_breakdown.append(
            {
                "category": r["category"],
                "count": int(r["count"]),
                "total_amount": amt,
                "percent_of_total": pct,
            }
        )

    mom_change_pct = (
        round(((total_expenses - prev_total) / prev_total) * 100, 1)
        if prev_total > 0
        else None
    )
    net_savings = round(total_income - total_expenses, 2)
    savings_rate = round((net_savings / total_income) * 100, 1) if total_income > 0 else None

    return {
        "user_id": user_id,
        "month": target_month,
        "period": {"start_date": start_date, "end_date": end_date},
        "totals": {
            "total_expenses": total_expenses,
            "expense_count": expense_count,
            "total_income": total_income,
            "net_savings": net_savings,
            "savings_rate_percent": savings_rate,
            "previous_month_expenses": prev_total,
            "month_over_month_change_percent": mom_change_pct,
        },
        "by_category": categories_breakdown,
        "top_expenses": top_expenses,
        "budget_alerts": [
            b for b in budget_info["budgets"] if b["status"] in ("warning", "exceeded")
        ],
        "budgets": budget_info["budgets"],
    }


async def spending_trends(
    user_id: str,
    months: int = 6,
    category: str | None = None,
) -> list[dict[str, Any]]:
    count = max(1, min(int(months), 36))
    curr = current_month_str()
    month_list = [curr]
    for _ in range(count - 1):
        month_list.append(previous_month_str(month_list[-1]))
    month_list.reverse()

    start_date, _ = month_bounds(month_list[0])
    _, end_date = month_bounds(month_list[-1])

    query = """
        SELECT
            substr(date, 1, 7) AS month,
            COUNT(*) AS count,
            CAST(ROUND(CAST(SUM(amount) AS NUMERIC), 2) AS DOUBLE PRECISION) AS total_amount
        FROM expenses
        WHERE user_id = ? AND date BETWEEN ? AND ?
    """
    params: list[Any] = [user_id, start_date, end_date]
    if category:
        query += " AND LOWER(category) = LOWER(?)"
        params.append(category.strip())
    query += " GROUP BY substr(date, 1, 7)"

    rows = await fetch_all(query, params)
    by_month = {r["month"]: r for r in rows}

    return [
        {
            "month": m,
            "count": int(by_month[m]["count"]) if m in by_month else 0,
            "total_amount": float(by_month[m]["total_amount"]) if m in by_month else 0.0,
        }
        for m in month_list
    ]
