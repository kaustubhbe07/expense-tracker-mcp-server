from typing import Any

from expense_tracker.db import add_category_atomic, load_categories, load_categories_raw


async def list_categories() -> dict[str, list[str]]:
    return await load_categories()


async def get_categories_raw() -> str:
    return await load_categories_raw()


async def add_category(category: str, subcategories: list[str] | None = None) -> dict[str, Any]:
    clean_cat = category.strip().lower().replace(" ", "_")
    if not clean_cat:
        raise ValueError("Category name cannot be empty.")

    merged = await add_category_atomic(clean_cat, subcategories)
    return {"status": "ok", "category": clean_cat, "subcategories": merged}
