import asyncio
from typing import Any

from expense_tracker.core.validators import (
    current_month_str,
    month_bounds,
    now_iso,
    validate_amount,
    validate_month,
)
from expense_tracker.db import fetch_all, transaction


async def set_budget(
    user_id: str,
    category: str,
    amount: float,
    month: str = "default",
    currency: str = "INR",
) -> dict[str, Any]:
    clean_cat = category.strip()
    if not clean_cat:
        raise ValueError("Category cannot be empty.")
    clean_amount = validate_amount(amount)
    clean_month = validate_month(month)
    clean_curr = currency.strip().upper() or "INR"
    ts = now_iso()

    async with transaction() as db:
        row = await db.fetch_one(
            """
            INSERT INTO budgets(user_id, category, month, amount, currency, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, category, month) DO UPDATE SET
                amount = excluded.amount,
                currency = excluded.currency,
                updated_at = excluded.updated_at
            RETURNING *
            """,
            (user_id, clean_cat, clean_month, clean_amount, clean_curr, ts, ts),
        )
        assert row is not None
    return {"status": "ok", "budget": row}


async def list_budgets(user_id: str, month: str | None = None) -> list[dict[str, Any]]:
    if month:
        clean_month = validate_month(month)
        return await fetch_all(
            "SELECT id, user_id, category, month, amount, currency FROM budgets WHERE user_id = ? AND month = ? ORDER BY category ASC",
            (user_id, clean_month),
        )
    return await fetch_all(
        "SELECT id, user_id, category, month, amount, currency FROM budgets WHERE user_id = ? ORDER BY month ASC, category ASC",
        (user_id,),
    )


async def delete_budget(user_id: str, category: str, month: str = "default") -> dict[str, Any]:
    clean_cat = category.strip()
    clean_month = validate_month(month)
    async with transaction() as db:
        deleted = await db.fetch_one(
            "DELETE FROM budgets WHERE user_id = ? AND LOWER(category) = LOWER(?) AND month = ? RETURNING *",
            (user_id, clean_cat, clean_month),
        )
        if not deleted:
            raise ValueError(
                f"Budget for user='{user_id}', category='{clean_cat}', month='{clean_month}' not found."
            )
    return {"status": "ok", "deleted": deleted}


async def get_budget_status(user_id: str, month: str | None = None) -> dict[str, Any]:
    target_month = validate_month(month) if month else current_month_str()
    if target_month == "default":
        target_month = current_month_str()
    start_date, end_date = month_bounds(target_month)

    budget_rows, spend_rows = await asyncio.gather(
        fetch_all(
            """
            SELECT category, month, amount, currency
            FROM budgets
            WHERE user_id = ? AND month IN ('default', ?)
            """,
            (user_id, target_month),
        ),
        fetch_all(
            """
            SELECT LOWER(category) AS cat_key, SUM(amount) AS spent
            FROM expenses
            WHERE user_id = ? AND date BETWEEN ? AND ?
            GROUP BY LOWER(category)
            """,
            (user_id, start_date, end_date),
        ),
    )

    effective_budgets: dict[str, dict[str, Any]] = {}
    for row in budget_rows:
        cat = row["category"]
        if cat not in effective_budgets or row["month"] == target_month:
            effective_budgets[cat] = row

    spend_by_cat: dict[str, float] = {}
    total_spent = 0.0
    for row in spend_rows:
        amt = round(float(row["spent"] or 0.0), 2)
        spend_by_cat[row["cat_key"]] = amt
        total_spent += amt
    total_spent = round(total_spent, 2)

    items: list[dict[str, Any]] = []
    for cat, b in sorted(effective_budgets.items(), key=lambda x: x[0].lower()):
        limit_amt = round(float(b["amount"]), 2)
        spent = total_spent if cat.lower() == "overall" else spend_by_cat.get(cat.lower(), 0.0)
        remaining = round(limit_amt - spent, 2)
        pct = round((spent / limit_amt) * 100, 1) if limit_amt > 0 else 0.0
        if spent > limit_amt:
            status = "exceeded"
        elif pct >= 80.0:
            status = "warning"
        else:
            status = "ok"

        items.append(
            {
                "category": cat,
                "budget_source": b["month"],
                "budget_amount": limit_amt,
                "spent": spent,
                "remaining": remaining,
                "percent_used": pct,
                "status": status,
                "currency": b["currency"],
            }
        )

    return {
        "user_id": user_id,
        "month": target_month,
        "start_date": start_date,
        "end_date": end_date,
        "total_spent": total_spent,
        "budgets": items,
    }
