"""Startup note fixture seeder populating InMemoryStore and MongoDB Atlas."""
import json
import logging
import re
from pathlib import Path

from api.core.collections import Collections
from api.core.in_memory_store import in_memory_store

logger = logging.getLogger("api.core.seeder")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = PROJECT_ROOT / "content" / "fixtures"


def seed_initial_notes(db=None) -> int:
    """
    Scans content/fixtures/**/*.json for all lecture notes.
    Seeds notes into in_memory_store (always, so offline dev has all notes immediately).
    If db is provided (MongoDB Atlas connected), performs UpdateOne upserts using
    $setOnInsert so existing database edits are preserved.
    Returns the total count of fixtures processed.
    """
    if not FIXTURES_DIR.exists():
        logger.warning("Fixtures directory %s does not exist.", FIXTURES_DIR)
        return 0

    fixture_files = list(FIXTURES_DIR.glob("**/*.json"))
    if not fixture_files:
        logger.warning("No JSON fixtures found to seed.")
        return 0

    operations = []
    loaded_count = 0

    for fpath in fixture_files:
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                note_data = json.load(f)

            note_id = note_data.get("note_id")
            if not note_id:
                continue

            if "term_number" not in note_data or not note_data["term_number"]:
                term = note_data.get("term", "")
                match = re.search(r"(\d+)", str(term))
                note_data["term_number"] = int(match.group(1)) if match else 1

            note_data.setdefault("schema_version", 1)
            note_data.setdefault("approval_status", "approved")

            in_memory_store.save_note(note_data)
            loaded_count += 1

            if db is not None:
                from pymongo import UpdateOne
                operations.append(
                    UpdateOne(
                        {"note_id": note_id},
                        {"$setOnInsert": note_data},
                        upsert=True,
                    )
                )
        except Exception as exc:
            logger.error("Error parsing fixture %s: %s", fpath, exc)

    if db is not None and operations:
        try:
            res = db[Collections.NOTES].bulk_write(operations, ordered=False)
            logger.info(
                "[Seeder] MongoDB Atlas notes seeded: %d new notes inserted.",
                res.upserted_count,
            )
        except Exception as exc:
            logger.error("[Seeder] MongoDB notes bulk_write failed: %s", exc)

    logger.info("[Seeder] Seeded %d lecture notes into InMemoryStore.", loaded_count)
    return loaded_count
