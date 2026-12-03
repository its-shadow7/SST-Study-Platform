"""Note fixture loader and separated InMemoryStore / MongoDB Atlas seeders."""
import json
import logging
import re
import threading
from pathlib import Path
from typing import List, Optional

from api.core.collections import Collections
from api.core.in_memory_store import InMemoryStore, in_memory_store

logger = logging.getLogger("api.core.seeder")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = PROJECT_ROOT / "content" / "fixtures"

_seed_lock = threading.Lock()


def load_fixture_notes(fixtures_dir: Optional[Path] = None) -> List[dict]:
    """Reads and normalizes all JSON lecture note fixtures under content/fixtures/."""
    target_dir = fixtures_dir or FIXTURES_DIR
    if not target_dir.exists():
        logger.warning("Fixtures directory %s does not exist.", target_dir)
        return []

    fixture_files = sorted(target_dir.glob("**/*.json"))
    if not fixture_files:
        logger.warning("No JSON fixtures found to seed.")
        return []

    notes: List[dict] = []
    for fpath in fixture_files:
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                note_data = json.load(f)

            if not isinstance(note_data, dict):
                continue
            note_id = note_data.get("note_id")
            if not note_id:
                continue

            if "term_number" not in note_data or not note_data["term_number"]:
                term = note_data.get("term", "")
                match = re.search(r"(\d+)", str(term))
                note_data["term_number"] = int(match.group(1)) if match else 1

            note_data.setdefault("schema_version", 1)
            note_data.setdefault("approval_status", "approved")
            notes.append(note_data)
        except Exception as exc:
            logger.error("Error parsing fixture %s: %s", fpath, exc)

    return notes


def seed_in_memory_notes(store: Optional[InMemoryStore] = None) -> int:
    """Seeds normalized fixture notes exclusively into the given InMemoryStore."""
    target_store = store or in_memory_store
    notes = load_fixture_notes()
    for note_data in notes:
        target_store.save_note(dict(note_data))
    target_store._fixtures_seeded = True
    logger.info("[Seeder] Seeded %d lecture notes into InMemoryStore.", len(notes))
    return len(notes)


def ensure_in_memory_seeded(store: Optional[InMemoryStore] = None) -> int:
    """Lazily seeds an InMemoryStore once for local development or in-memory tests."""
    target_store = store or in_memory_store
    if getattr(target_store, "_fixtures_seeded", False):
        return len(target_store.notes)
    with _seed_lock:
        if getattr(target_store, "_fixtures_seeded", False):
            return len(target_store.notes)
        return seed_in_memory_notes(target_store)


def seed_mongo_notes(
    db, force_overwrite: bool = False, *, fixtures_dir: Optional[Path] = None
) -> int:
    """
    Seeds normalized fixture notes exclusively into MongoDB Atlas without mutating
    the process-local InMemoryStore. Preserves existing MongoDB edits by default
    via $setOnInsert unless force_overwrite=True.
    Raises RuntimeError if no fixtures exist or post-seed catalogue verification fails.
    """
    notes = load_fixture_notes(fixtures_dir=fixtures_dir)
    if not notes:
        raise RuntimeError(
            "Bootstrap aborted: no valid lecture note fixtures found to seed into MongoDB."
        )

    from pymongo import UpdateOne

    operations = [
        UpdateOne(
            {"note_id": note_data["note_id"]},
            {"$set": dict(note_data)} if force_overwrite else {"$setOnInsert": dict(note_data)},
            upsert=True,
        )
        for note_data in notes
    ]
    res = db[Collections.NOTES].bulk_write(operations, ordered=False)
    logger.info(
        "[Seeder] MongoDB notes seeded: %d processed (%d inserted, %d modified).",
        len(operations),
        res.upserted_count,
        res.modified_count,
    )
    has_approved = db[Collections.NOTES].find_one({"approval_status": "approved"}, {"_id": 1})
    if not has_approved:
        raise RuntimeError(
            "Post-bootstrap verification failed: no approved notes exist in MongoDB notes collection."
        )
    return len(notes)


def seed_initial_notes(db=None, force_overwrite: bool = False) -> int:
    """
    Seeds fixture notes into MongoDB when `db` is provided, or into the local
    InMemoryStore when `db` is None. Never writes MongoDB data into memory or vice versa.
    """
    if db is not None:
        return seed_mongo_notes(db, force_overwrite=force_overwrite)
    return seed_in_memory_notes(in_memory_store)
