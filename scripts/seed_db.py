"""
Database bootstrap CLI utility for SST Study Platform.

Ensures MongoDB indexes and validates/seeds all JSON lecture note fixtures
from content/fixtures/ into MongoDB Atlas (without mutating InMemoryStore when
MongoDB is configured). In offline dev/CI mode (empty MONGODB_URI), validates all
fixtures against NoteDocument and loads them into InMemoryStore.
"""
import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Optional

# Add project root to sys.path
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from api.core.config import settings
from api.core.database import ensure_mongo_indexes, get_mongo_db, in_memory_store
from api.repositories.collections import Collections
from api.schemas.note import NoteDocument, extract_term_number

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("seed_db")


def load_validated_fixtures(fixtures_dir: Optional[Path] = None) -> list[dict]:
    target_dir = fixtures_dir or (project_root / "content" / "fixtures")
    if not target_dir.exists():
        logger.error("Fixtures directory not found: %s", target_dir)
        sys.exit(1)

    json_files = sorted(list(target_dir.rglob("*.json")))
    if not json_files:
        logger.error("No JSON fixtures found in %s; refusing empty bootstrap.", target_dir)
        sys.exit(1)

    logger.info("Found %d fixture files in %s", len(json_files), target_dir)

    validated_notes: list[dict] = []
    errors = 0
    for file_path in json_files:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if not isinstance(data, dict) or "note_id" not in data:
                continue

            if not data.get("term_number"):
                data["term_number"] = extract_term_number(data.get("term", "Term 1"))

            note_obj = NoteDocument(**data)
            note_dict = note_obj.model_dump(by_alias=True)
            note_dict["note_id"] = note_dict["note_id"].lower().strip()
            validated_notes.append(note_dict)
        except Exception as exc:
            logger.error("Failed to validate fixture %s: %s", file_path.name, exc)
            errors += 1

    if errors > 0:
        logger.error("Aborting due to %d fixture validation error(s).", errors)
        sys.exit(1)

    if not validated_notes:
        logger.error("No valid lecture note fixtures loaded from %s.", target_dir)
        sys.exit(1)

    return validated_notes


def bootstrap_cli(
    force_overwrite: bool = False,
    indexes_only: bool = False,
    seed_only: bool = False,
    fixtures_dir: Optional[Path] = None,
) -> None:
    db = get_mongo_db()
    if db is None and settings.is_production:
        logger.error("Production bootstrap aborted: MongoDB connection is unavailable.")
        sys.exit(1)

    if db is not None and not seed_only:
        ensure_mongo_indexes(db)
        logger.info("Ensured MongoDB indexes on '%s'.", db.name)

    if indexes_only:
        if db is None:
            logger.warning("No MongoDB connection configured; skipped index creation.")
        return

    validated_notes = load_validated_fixtures(fixtures_dir=fixtures_dir)

    if db is not None:
        from pymongo import UpdateOne

        operations = [
            UpdateOne(
                {"note_id": note_dict["note_id"]},
                {"$set": note_dict} if force_overwrite else {"$setOnInsert": note_dict},
                upsert=True,
            )
            for note_dict in validated_notes
        ]
        res = db[Collections.NOTES].bulk_write(operations, ordered=False)
        verified = db[Collections.NOTES].find_one({"approval_status": "approved"}, {"_id": 1})
        if not verified:
            logger.error(
                "Post-bootstrap catalogue verification failed: no approved notes exist in '%s'.",
                db.name,
            )
            sys.exit(1)
        logger.info(
            "MongoDB bootstrap complete for '%s': %d notes processed (%d inserted, %d modified).",
            db.name,
            len(operations),
            res.upserted_count,
            res.modified_count,
        )
    else:
        for note_dict in validated_notes:
            in_memory_store.save_note(note_dict)
        in_memory_store._fixtures_seeded = True
        logger.info(
            "Validation/bootstrap complete in offline dev mode: %d notes loaded into InMemoryStore.",
            len(validated_notes),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Ensure MongoDB indexes and seed validated lecture note fixtures."
    )
    parser.add_argument(
        "--force",
        "-f",
        action="store_true",
        help="Overwrite existing note documents in MongoDB instead of $setOnInsert.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--indexes-only",
        action="store_true",
        help="Only create/verify MongoDB indexes without seeding notes.",
    )
    mode_group.add_argument(
        "--seed-only",
        action="store_true",
        help="Only validate and seed note fixtures without creating MongoDB indexes.",
    )
    args = parser.parse_args()
    bootstrap_cli(
        force_overwrite=args.force,
        indexes_only=args.indexes_only,
        seed_only=args.seed_only,
    )
