import asyncio
from typing import Any

from expense_tracker.core.validators import now_iso, validate_amount, validate_date
from expense_tracker.db import fetch_all, fetch_one, transaction


async def add_income(
    user_id: str,
    date: str,
    amount: float,
    source: str,
    note: str = "",
    currency: str = "INR",
) -> dict[str, Any]:
    clean_date = validate_date(date)
    clean_amount = validate_amount(amount)
    clean_source = source.strip()
    if not clean_source:
        raise ValueError("Income source cannot be empty.")

    async with transaction() as db:
        row = await db.fetch_one(
            """
            INSERT INTO income(user_id, date, amount, source, note, currency, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            RETURNING *
            """,
            (
                user_id,
                clean_date,
                clean_amount,
                clean_source,
                note.strip(),
                currency.strip().upper() or "INR",
                now_iso(),
            ),
        )
        assert row is not None
    return {"status": "ok", "id": row["id"], "income": row}


async def list_income(
    user_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    source: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = ["user_id = ?"]
    params: list[Any] = [user_id]
    if start_date:
        clauses.append("date >= ?")
        params.append(validate_date(start_date))
    if end_date:
        clauses.append("date <= ?")
        params.append(validate_date(end_date))
    if source:
        clauses.append("LOWER(source) = LOWER(?)")
        params.append(source.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}"
    safe_limit = max(1, min(int(limit), 500))
    params.append(safe_limit)

    return await fetch_all(
        f"SELECT id, user_id, date, amount, source, note, currency FROM income {where_sql} ORDER BY date DESC, id DESC LIMIT ?",
        params,
    )


async def delete_income(user_id: str, income_id: int) -> dict[str, Any]:
    async with transaction() as db:
        deleted = await db.fetch_one(
            "DELETE FROM income WHERE id = ? AND user_id = ? RETURNING *",
            (income_id, user_id),
        )
        if not deleted:
            raise ValueError(f"Income with id={income_id} not found for user '{user_id}'.")
    return {"status": "ok", "deleted": deleted}


async def get_cashflow(user_id: str, start_date: str, end_date: str) -> dict[str, Any]:
    s = validate_date(start_date)
    e = validate_date(end_date)

    inc, exp = await asyncio.gather(
        fetch_one(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM income WHERE user_id = ? AND date BETWEEN ? AND ?",
            (user_id, s, e),
        ),
        fetch_one(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE user_id = ? AND date BETWEEN ? AND ?",
            (user_id, s, e),
        ),
    )

    total_income = round(float(inc["total"]), 2) if inc else 0.0
    total_expenses = round(float(exp["total"]), 2) if exp else 0.0
    net_savings = round(total_income - total_expenses, 2)
    savings_rate = round((net_savings / total_income) * 100, 1) if total_income > 0 else None

    return {
        "user_id": user_id,
        "start_date": s,
        "end_date": e,
        "total_income": total_income,
        "total_expenses": total_expenses,
        "net_savings": net_savings,
        "savings_rate_percent": savings_rate,
    }
