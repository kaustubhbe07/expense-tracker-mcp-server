import asyncio
import json
import os
import tempfile

from expense_tracker.config import get_categories_path
from expense_tracker.db.connection import get_loop_lock


def _read_json_sync(path: str) -> dict[str, list[str]]:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _atomic_write_json_sync(path: str, data: dict[str, list[str]]) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".categories_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


async def load_categories() -> dict[str, list[str]]:
    return await asyncio.to_thread(_read_json_sync, get_categories_path())


async def load_categories_raw() -> str:
    path = get_categories_path()

    def _read_text() -> str:
        if not os.path.exists(path):
            return "{}"
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    return await asyncio.to_thread(_read_text)


async def add_category_atomic(category: str, subcategories: list[str] | None = None) -> list[str]:
    """Read-modify-write categories.json atomically under an async lock."""
    path = get_categories_path()
    lock = get_loop_lock(f"cats:{path}")
    async with lock:
        data = await asyncio.to_thread(_read_json_sync, path)
        existing = data.get(category, [])
        new_subs = [
            s.strip().lower().replace(" ", "_") for s in (subcategories or []) if s.strip()
        ]
        merged = list(dict.fromkeys([*existing, *new_subs]))
        if "other" not in merged:
            merged.append("other")
        data[category] = merged
        await asyncio.to_thread(_atomic_write_json_sync, path, data)
        return merged
