import csv
import io
import json
from typing import Any

from expense_tracker.core.validators import now_iso, validate_amount, validate_date
from expense_tracker.db import fetch_all, fetch_one, load_categories, transaction


async def add_expense(
    user_id: str,
    date: str,
    amount: float,
    category: str,
    subcategory: str = "",
    note: str = "",
    currency: str = "INR",
    payment_method: str = "",
    tags: str = "",
) -> dict[str, Any]:
    clean_date = validate_date(date)
    clean_amount = validate_amount(amount)
    clean_cat = category.strip()
    if not clean_cat:
        raise ValueError("Category cannot be empty.")

    categories = await load_categories()
    known_cats = {k.lower(): k for k in categories.keys()}
    warning = None
    if clean_cat.lower() not in known_cats:
        warning = (
            f"Category '{clean_cat}' is not in categories.json; saved as-is. "
            "Use list_categories or add_category to manage standard categories."
        )

    async with transaction() as db:
        row = await db.fetch_one(
            """
            INSERT INTO expenses(user_id, date, amount, category, subcategory, note, currency, payment_method, tags, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING *
            """,
            (
                user_id,
                clean_date,
                clean_amount,
                clean_cat,
                subcategory.strip(),
                note.strip(),
                currency.strip().upper() or "INR",
                payment_method.strip(),
                tags.strip(),
                now_iso(),
            ),
        )
        assert row is not None

    result: dict[str, Any] = {"status": "ok", "id": row["id"], "expense": row}
    if warning:
        result["warning"] = warning
    return result


async def bulk_add_expenses(
    user_id: str,
    expenses: list[dict[str, Any]],
) -> dict[str, Any]:
    if not expenses:
        raise ValueError("expenses list cannot be empty.")

    inserted_ids: list[int] = []
    created_at = now_iso()
    rows_to_insert = []

    for idx, item in enumerate(expenses):
        try:
            d = validate_date(str(item["date"]))
            amt = validate_amount(float(item["amount"]))
            cat = str(item["category"]).strip()
            if not cat:
                raise ValueError("Category cannot be empty.")
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"Invalid expense at index {idx}: {exc}") from exc

        rows_to_insert.append(
            (
                user_id,
                d,
                amt,
                cat,
                str(item.get("subcategory", "")).strip(),
                str(item.get("note", "")).strip(),
                str(item.get("currency", "INR")).strip().upper() or "INR",
                str(item.get("payment_method", "")).strip(),
                str(item.get("tags", "")).strip(),
                created_at,
            )
        )

    async with transaction() as db:
        for row_vals in rows_to_insert:
            row = await db.fetch_one(
                """
                INSERT INTO expenses(user_id, date, amount, category, subcategory, note, currency, payment_method, tags, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                row_vals,
            )
            assert row is not None
            inserted_ids.append(int(row["id"]))

    return {
        "status": "ok",
        "user_id": user_id,
        "inserted_count": len(inserted_ids),
        "ids": inserted_ids,
    }


async def get_expense(user_id: str, expense_id: int) -> dict[str, Any]:
    row = await fetch_one(
        "SELECT * FROM expenses WHERE id = ? AND user_id = ?",
        (expense_id, user_id),
    )
    if not row:
        raise ValueError(f"Expense with id={expense_id} not found for user '{user_id}'.")
    return row


async def update_expense(
    user_id: str,
    expense_id: int,
    date: str | None = None,
    amount: float | None = None,
    category: str | None = None,
    subcategory: str | None = None,
    note: str | None = None,
    currency: str | None = None,
    payment_method: str | None = None,
    tags: str | None = None,
) -> dict[str, Any]:
    updates: list[str] = []
    params: list[Any] = []

    if date is not None:
        updates.append("date = ?")
        params.append(validate_date(date))
    if amount is not None:
        updates.append("amount = ?")
        params.append(validate_amount(amount))
    if category is not None:
        clean_cat = category.strip()
        if not clean_cat:
            raise ValueError("Category cannot be empty.")
        updates.append("category = ?")
        params.append(clean_cat)
    if subcategory is not None:
        updates.append("subcategory = ?")
        params.append(subcategory.strip())
    if note is not None:
        updates.append("note = ?")
        params.append(note.strip())
    if currency is not None:
        updates.append("currency = ?")
        params.append(currency.strip().upper() or "INR")
    if payment_method is not None:
        updates.append("payment_method = ?")
        params.append(payment_method.strip())
    if tags is not None:
        updates.append("tags = ?")
        params.append(tags.strip())

    if not updates:
        raise ValueError("No fields provided to update.")

    params.extend([expense_id, user_id])
    async with transaction() as db:
        updated = await db.fetch_one(
            f"UPDATE expenses SET {', '.join(updates)} WHERE id = ? AND user_id = ? RETURNING *",
            params,
        )
        if not updated:
            raise ValueError(f"Expense with id={expense_id} not found for user '{user_id}'.")

    return {"status": "ok", "expense": updated}


async def delete_expense(user_id: str, expense_id: int) -> dict[str, Any]:
    async with transaction() as db:
        deleted = await db.fetch_one(
            "DELETE FROM expenses WHERE id = ? AND user_id = ? RETURNING *",
            (expense_id, user_id),
        )
        if not deleted:
            raise ValueError(f"Expense with id={expense_id} not found for user '{user_id}'.")
    return {"status": "ok", "deleted": deleted}


async def list_expenses(
    user_id: str,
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
) -> list[dict[str, Any]]:
    clauses: list[str] = ["user_id = ?"]
    params: list[Any] = [user_id]

    if start_date:
        clauses.append("date >= ?")
        params.append(validate_date(start_date))
    if end_date:
        clauses.append("date <= ?")
        params.append(validate_date(end_date))
    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())
    if subcategory:
        clauses.append("LOWER(subcategory) = LOWER(?)")
        params.append(subcategory.strip())
    if payment_method:
        clauses.append("LOWER(payment_method) = LOWER(?)")
        params.append(payment_method.strip())
    if min_amount is not None:
        clauses.append("amount >= ?")
        params.append(float(min_amount))
    if max_amount is not None:
        clauses.append("amount <= ?")
        params.append(float(max_amount))
    if search:
        like = f"%{search.strip().lower()}%"
        clauses.append(
            "(LOWER(note) LIKE ? OR LOWER(category) LIKE ? OR LOWER(subcategory) LIKE ? OR LOWER(tags) LIKE ?)"
        )
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    safe_limit = max(1, min(int(limit), 500))
    safe_offset = max(0, int(offset))

    query = f"""
        SELECT id, user_id, date, amount, category, subcategory, note, currency, payment_method, tags
        FROM expenses
        {where_sql}
        ORDER BY date DESC, id DESC
        LIMIT ? OFFSET ?
    """
    params.extend([safe_limit, safe_offset])
    return await fetch_all(query, params)


async def export_expenses(
    user_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    fmt: str = "csv",
) -> dict[str, Any]:
    clean_fmt = fmt.strip().lower()
    if clean_fmt not in ("csv", "json"):
        raise ValueError("format must be 'csv' or 'json'.")

    clauses: list[str] = ["user_id = ?"]
    params: list[Any] = [user_id]
    if start_date:
        clauses.append("date >= ?")
        params.append(validate_date(start_date))
    if end_date:
        clauses.append("date <= ?")
        params.append(validate_date(end_date))
    where_sql = f"WHERE {' AND '.join(clauses)}"

    records = await fetch_all(
        f"""
        SELECT id, user_id, date, amount, category, subcategory, note, currency, payment_method, tags
        FROM expenses
        {where_sql}
        ORDER BY date ASC, id ASC
        """,
        params,
    )

    if clean_fmt == "json":
        content = json.dumps(records, indent=2)
    else:
        buf = io.StringIO()
        fieldnames = [
            "id",
            "user_id",
            "date",
            "amount",
            "category",
            "subcategory",
            "note",
            "currency",
            "payment_method",
            "tags",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
        content = buf.getvalue()

    return {
        "status": "ok",
        "user_id": user_id,
        "format": clean_fmt,
        "count": len(records),
        "content": content,
    }


async def import_expenses_csv(
    user_id: str,
    csv_content: str,
    default_currency: str = "INR",
) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(csv_content.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV content is empty or missing headers.")

    required = {"date", "amount", "category"}
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    if not required.issubset(headers):
        raise ValueError(f"CSV must include columns: {sorted(required)}. Found: {sorted(headers)}")

    items: list[dict[str, Any]] = []
    for row in reader:
        norm = {k.strip().lower(): (v.strip() if v else "") for k, v in row.items() if k}
        items.append(
            {
                "date": norm["date"],
                "amount": float(norm["amount"]),
                "category": norm["category"],
                "subcategory": norm.get("subcategory", ""),
                "note": norm.get("note", ""),
                "currency": norm.get("currency") or default_currency,
                "payment_method": norm.get("payment_method", ""),
                "tags": norm.get("tags", ""),
            }
        )

    return await bulk_add_expenses(user_id=user_id, expenses=items)
