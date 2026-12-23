from typing import Any

from expense_tracker.core.validators import (
    advance_date,
    now_iso,
    today_str,
    validate_amount,
    validate_date,
    validate_frequency,
)
from expense_tracker.db import fetch_all, transaction


async def add_recurring_expense(
    user_id: str,
    name: str,
    amount: float,
    category: str,
    frequency: str,
    next_due_date: str,
    subcategory: str = "",
    payment_method: str = "",
    note: str = "",
    currency: str = "INR",
) -> dict[str, Any]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Recurring expense name cannot be empty.")
    clean_amount = validate_amount(amount)
    clean_cat = category.strip()
    if not clean_cat:
        raise ValueError("Category cannot be empty.")
    clean_freq = validate_frequency(frequency)
    clean_due = validate_date(next_due_date)

    async with transaction() as db:
        row = await db.fetch_one(
            """
            INSERT INTO recurring_expenses(
                user_id, name, amount, category, subcategory, frequency, next_due_date,
                payment_method, note, currency, active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            RETURNING *
            """,
            (
                user_id,
                clean_name,
                clean_amount,
                clean_cat,
                subcategory.strip(),
                clean_freq,
                clean_due,
                payment_method.strip(),
                note.strip(),
                currency.strip().upper() or "INR",
                now_iso(),
            ),
        )
        assert row is not None
    return {"status": "ok", "id": row["id"], "recurring_expense": row}


async def list_recurring_expenses(
    user_id: str,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    if active_only:
        return await fetch_all(
            "SELECT * FROM recurring_expenses WHERE user_id = ? AND active = 1 ORDER BY next_due_date ASC",
            (user_id,),
        )
    return await fetch_all(
        "SELECT * FROM recurring_expenses WHERE user_id = ? ORDER BY active DESC, next_due_date ASC",
        (user_id,),
    )


async def toggle_recurring_expense(
    user_id: str,
    recurring_id: int,
    active: bool,
) -> dict[str, Any]:
    async with transaction() as db:
        updated = await db.fetch_one(
            "UPDATE recurring_expenses SET active = ? WHERE id = ? AND user_id = ? RETURNING *",
            (1 if active else 0, recurring_id, user_id),
        )
        if not updated:
            raise ValueError(
                f"Recurring expense with id={recurring_id} not found for user '{user_id}'."
            )
    return {"status": "ok", "recurring_expense": updated}


async def delete_recurring_expense(user_id: str, recurring_id: int) -> dict[str, Any]:
    async with transaction() as db:
        deleted = await db.fetch_one(
            "DELETE FROM recurring_expenses WHERE id = ? AND user_id = ? RETURNING *",
            (recurring_id, user_id),
        )
        if not deleted:
            raise ValueError(
                f"Recurring expense with id={recurring_id} not found for user '{user_id}'."
            )
    return {"status": "ok", "deleted": deleted}


async def process_due_recurring(
    user_id: str,
    as_of_date: str | None = None,
) -> dict[str, Any]:
    cutoff = validate_date(as_of_date) if as_of_date else today_str()
    logged: list[dict[str, Any]] = []
    ts = now_iso()

    async with transaction(immediate=True) as db:
        due_rows = await db.fetch_all(
            f"""
            SELECT * FROM recurring_expenses
            WHERE user_id = ? AND active = 1 AND next_due_date <= ?
            ORDER BY next_due_date ASC{db.for_update_clause}
            """,
            (user_id, cutoff),
        )

        for rec in due_rows:
            due_date = rec["next_due_date"]
            steps = 0
            while due_date <= cutoff and steps < 60:
                note_text = rec["note"] or f"Recurring: {rec['name']}"
                ins_row = await db.fetch_one(
                    """
                    INSERT INTO expenses(user_id, date, amount, category, subcategory, note, currency, payment_method, tags, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    (
                        user_id,
                        due_date,
                        rec["amount"],
                        rec["category"],
                        rec["subcategory"],
                        note_text,
                        rec["currency"],
                        rec["payment_method"],
                        "recurring",
                        ts,
                    ),
                )
                assert ins_row is not None
                logged.append(
                    {
                        "recurring_id": rec["id"],
                        "name": rec["name"],
                        "expense_id": ins_row["id"],
                        "date": due_date,
                        "amount": rec["amount"],
                    }
                )
                due_date = advance_date(due_date, rec["frequency"])
                steps += 1

            await db.execute(
                "UPDATE recurring_expenses SET next_due_date = ? WHERE id = ? AND user_id = ?",
                (due_date, rec["id"], user_id),
            )

    return {
        "status": "ok",
        "user_id": user_id,
        "as_of_date": cutoff,
        "logged_count": len(logged),
        "logged": logged,
    }
