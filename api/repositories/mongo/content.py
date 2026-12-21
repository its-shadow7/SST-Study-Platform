"""MongoDB notes and bookmarks repository implementations."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.repositories.collections import Collections
from api.schemas.note import extract_term_number


class _MongoBookmarksRepo:
    def __init__(self, db):
        self._col = db[Collections.BOOKMARKS]

    def list_for_user(self, user_id: str) -> List[dict]:
        return [
            {"note_id": doc["note_id"], "created_at": doc.get("created_at", "")}
            for doc in self._col.find({"user_id": user_id}).sort("created_at", -1)
        ]

    def add(self, user_id: str, note_id: str) -> bool:
        now_str = datetime.now(timezone.utc).isoformat()
        res = self._col.update_one(
            {"user_id": user_id, "note_id": note_id},
            {"$setOnInsert": {"user_id": user_id, "note_id": note_id, "created_at": now_str}},
            upsert=True,
        )
        return bool(res.upserted_id)

    def remove(self, user_id: str, note_id: str) -> None:
        self._col.delete_one({"user_id": user_id, "note_id": note_id})


class _MongoNotesRepo:
    def __init__(self, db):
        self._col = db[Collections.NOTES]

    def list_notes(
        self,
        max_allowed_term: Optional[int] = None,
        include_drafts: bool = False,
        legacy_published_only: bool = False,
    ) -> List[dict]:
        if legacy_published_only:
            return list(self._col.find({"status": "published"}, {"_id": 0}))

        query: Dict[str, Any] = {}
        if not include_drafts:
            query["approval_status"] = "approved"
        if max_allowed_term is not None:
            query["term_number"] = {"$lte": max_allowed_term}

        cursor = self._col.find(
            query, {"_id": 0, "sections": 0, "quiz": 0}
        ).sort([("term_number", 1), ("subject_code", 1), ("note_id", 1)])

        notes_list: List[dict] = []
        for doc in cursor:
            if not doc.get("term_number"):
                doc["term_number"] = extract_term_number(doc.get("term", ""))
            notes_list.append(doc)

        return notes_list

    def get_by_id(self, note_id: str) -> Optional[dict]:
        return self._col.find_one({"note_id": note_id}, {"_id": 0})

    def get_access_meta(self, note_id: str) -> Optional[dict]:
        return self._col.find_one(
            {"note_id": note_id},
            {"_id": 0, "note_id": 1, "term": 1, "term_number": 1, "approval_status": 1},
        )

    def get_quiz_doc(self, note_id: str) -> Optional[dict]:
        return self._col.find_one(
            {"note_id": note_id},
            {
                "_id": 0,
                "note_id": 1,
                "term": 1,
                "term_number": 1,
                "approval_status": 1,
                "topic_title": 1,
                "quiz": 1,
            },
        )

    def get_content_session_meta(self, note_id: str) -> Optional[dict]:
        return self._col.find_one(
            {"note_id": note_id},
            {
                "_id": 0,
                "note_id": 1,
                "term": 1,
                "term_number": 1,
                "approval_status": 1,
                "content_format": 1,
                "html_package": 1,
            },
        )

    def exists(self, note_id: str) -> bool:
        return self._col.count_documents({"note_id": note_id}, limit=1) > 0

    def create(self, note_data: dict) -> dict:
        note_id = note_data["note_id"]
        if self._col.find_one({"note_id": note_id}):
            raise KeyError(note_id)
        payload = dict(note_data)
        try:
            self._col.insert_one(payload)
        except DuplicateKeyError:
            raise KeyError(note_id)
        payload.pop("_id", None)
        return payload

    def upsert(self, note_id: str, note_data: dict) -> dict:
        payload = dict(note_data)
        payload["note_id"] = note_id
        payload.pop("_id", None)
        on_insert: Dict[str, Any] = {}
        if "schema_version" not in payload:
            on_insert["schema_version"] = 1
        if "content_format" not in payload:
            on_insert["content_format"] = "legacy_json"
        update_doc: Dict[str, Any] = {"$set": payload}
        if on_insert:
            update_doc["$setOnInsert"] = on_insert
        saved = self._col.find_one_and_update(
            {"note_id": note_id},
            update_doc,
            upsert=True,
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
        return dict(saved or payload)

    def publish_html_package_version(
        self,
        note_id: str,
        *,
        term: str,
        term_number: int,
        subject_code: str,
        topic_title: str,
        version_entry: dict,
        now_iso: str,
        actor: str,
        return_transition: bool = False,
    ):
        target_version = int(version_entry["version"])
        for _ in range(8):
            existing = self._col.find_one({"note_id": note_id}, {"_id": 0})
            if existing is None:
                prev_state = {
                    "note_existed": False,
                    "had_html_package": False,
                    "previous_version": None,
                    "previous_revision": None,
                    "previous_content_format": None,
                    "previous_schema_version": None,
                }
                new_doc = {
                    "schema_version": 2,
                    "note_id": note_id,
                    "term": term,
                    "term_number": term_number,
                    "subject_code": subject_code,
                    "topic_title": topic_title,
                    "tags": [],
                    "learning_objectives": [],
                    "summary": "",
                    "key_takeaways": [],
                    "sections": [],
                    "approval_status": "approved",
                    "content_format": "html_package",
                    "html_package": {
                        "current_version": target_version,
                        "storage_prefix": version_entry["storage_prefix"],
                        "entry_file": version_entry["entry_file"],
                        "content_checksum": version_entry["checksum"],
                        "bridge_protocol_version": int(version_entry["bridge_protocol_version"]),
                        "published_at": now_iso,
                        "published_by": actor,
                        "revision": 1,
                        "versions": [dict(version_entry)],
                    },
                    "last_updated": now_iso,
                }
                try:
                    self._col.insert_one(dict(new_doc))
                    return (new_doc, prev_state) if return_transition else new_doc
                except DuplicateKeyError:
                    continue

            existing_pkg = existing.get("html_package")
            if existing_pkg is None:
                prev_state = {
                    "note_existed": True,
                    "had_html_package": False,
                    "previous_version": None,
                    "previous_revision": None,
                    "previous_content_format": existing.get("content_format", "legacy_json"),
                    "previous_schema_version": int(existing.get("schema_version") or 1),
                }
                cas_filter: Dict[str, Any] = {
                    "note_id": note_id,
                    "$or": [{"html_package": None}, {"html_package": {"$exists": False}}],
                }
                saved = self._col.find_one_and_update(
                    cas_filter,
                    {
                        "$set": {
                            "schema_version": 2,
                            "term": term,
                            "term_number": term_number,
                            "subject_code": subject_code,
                            "topic_title": topic_title,
                            "content_format": "html_package",
                            "last_updated": now_iso,
                            "html_package": {
                                "current_version": target_version,
                                "storage_prefix": version_entry["storage_prefix"],
                                "entry_file": version_entry["entry_file"],
                                "content_checksum": version_entry["checksum"],
                                "bridge_protocol_version": int(version_entry["bridge_protocol_version"]),
                                "published_at": now_iso,
                                "published_by": actor,
                                "revision": 1,
                                "versions": [dict(version_entry)],
                            },
                        }
                    },
                    return_document=ReturnDocument.AFTER,
                    projection={"_id": 0},
                )
                if saved is not None:
                    saved_dict = dict(saved)
                    return (saved_dict, prev_state) if return_transition else saved_dict
                continue

            prev_state = {
                "note_existed": True,
                "had_html_package": True,
                "previous_version": (
                    int(existing_pkg["current_version"])
                    if existing_pkg.get("current_version") is not None
                    else None
                ),
                "previous_revision": (
                    int(existing_pkg["revision"])
                    if existing_pkg.get("revision") is not None
                    else None
                ),
                "previous_content_format": existing.get("content_format", "html_package"),
                "previous_schema_version": int(existing.get("schema_version") or 2),
            }
            versions = list(existing_pkg.get("versions") or [])
            matched = next((v for v in versions if int(v.get("version", -1)) == target_version), None)
            if matched is not None and matched.get("checksum") != version_entry["checksum"]:
                raise ValueError(
                    f"Version {target_version} is already registered for '{note_id}' with a different checksum."
                )

            if "revision" in existing_pkg and existing_pkg["revision"] is not None:
                next_rev = int(existing_pkg["revision"]) + 1
                cas_filter = {"note_id": note_id, "html_package.revision": int(existing_pkg["revision"])}
            else:
                next_rev = 1
                cas_filter = {"note_id": note_id, "html_package.revision": {"$exists": False}}

            update_doc: Dict[str, Any] = {
                "$set": {
                    "schema_version": 2,
                    "term": term,
                    "term_number": term_number,
                    "subject_code": subject_code,
                    "topic_title": topic_title,
                    "content_format": "html_package",
                    "last_updated": now_iso,
                    "html_package.current_version": target_version,
                    "html_package.storage_prefix": version_entry["storage_prefix"],
                    "html_package.entry_file": version_entry["entry_file"],
                    "html_package.content_checksum": version_entry["checksum"],
                    "html_package.bridge_protocol_version": int(version_entry["bridge_protocol_version"]),
                    "html_package.published_at": now_iso,
                    "html_package.published_by": actor,
                    "html_package.revision": next_rev,
                }
            }
            if matched is None:
                update_doc["$push"] = {"html_package.versions": dict(version_entry)}

            saved = self._col.find_one_and_update(
                cas_filter,
                update_doc,
                return_document=ReturnDocument.AFTER,
                projection={"_id": 0},
            )
            if saved is not None:
                saved_dict = dict(saved)
                return (saved_dict, prev_state) if return_transition else saved_dict

        raise RuntimeError(f"Concurrent publication conflict for '{note_id}'; please retry.")

    def rollback_html_package_version(
        self,
        note_id: str,
        version: int,
        *,
        actor: str,
        now_iso: str,
        expected_revision: Optional[int] = None,
    ) -> dict:
        doc = self._col.find_one({"note_id": note_id}, {"_id": 0, "content_format": 1, "html_package": 1})
        if not doc:
            raise KeyError(note_id)
        if doc.get("content_format") != "html_package" or not doc.get("html_package"):
            raise ValueError("Lecture does not have an HTML package to roll back.")
        pkg = doc["html_package"]
        versions = pkg.get("versions") or []
        target = next((v for v in versions if int(v.get("version", -1)) == version), None)
        if not target:
            raise LookupError(f"Version {version} not found in lecture version history.")

        cas_filter: Dict[str, Any] = {
            "note_id": note_id,
            "content_format": "html_package",
            "html_package.versions": {"$elemMatch": {"version": version}},
        }
        if expected_revision is not None:
            current_rev = pkg.get("revision")
            if current_rev is None or int(current_rev) != int(expected_revision):
                raise RuntimeError(
                    f"Concurrent modification detected during rollback of '{note_id}'; "
                    f"expected revision {expected_revision}, found {current_rev}."
                )
            cas_filter["html_package.revision"] = int(expected_revision)

        saved = self._col.find_one_and_update(
            cas_filter,
            {
                "$set": {
                    "html_package.current_version": version,
                    "html_package.storage_prefix": target["storage_prefix"],
                    "html_package.content_checksum": target["checksum"],
                    "html_package.entry_file": target.get("entry_file", "index.html"),
                    "html_package.bridge_protocol_version": int(target.get("bridge_protocol_version", 1)),
                    "html_package.published_at": now_iso,
                    "html_package.published_by": actor,
                    "last_updated": now_iso,
                },
                "$inc": {"html_package.revision": 1},
            },
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
        if not saved:
            if expected_revision is not None:
                raise RuntimeError(
                    f"Concurrent modification detected during rollback of '{note_id}'; "
                    f"expected revision {expected_revision}."
                )
            raise LookupError(f"Version {version} not found in lecture version history.")
        return dict(saved)

    def deactivate_first_html_package(
        self,
        note_id: str,
        *,
        expected_revision: int,
        previous_content_format: Optional[str],
        previous_schema_version: Optional[int],
        note_existed: bool,
        actor: str,
        now_iso: str,
    ) -> dict:
        doc = self._col.find_one({"note_id": note_id}, {"_id": 0, "content_format": 1, "html_package": 1})
        if not doc:
            raise KeyError(note_id)
        pkg = doc.get("html_package")
        if doc.get("content_format") != "html_package" or not pkg:
            raise ValueError("Lecture does not have an HTML package to deactivate.")
        current_rev = pkg.get("revision")
        if current_rev is None or int(current_rev) != int(expected_revision):
            raise RuntimeError(
                f"Concurrent modification detected during first-activation rollback of '{note_id}'; "
                f"expected revision {expected_revision}, found {current_rev}."
            )

        set_fields: Dict[str, Any] = {
            "content_format": previous_content_format or "legacy_json",
            "schema_version": int(previous_schema_version or 1),
            "last_updated": now_iso,
        }
        if not note_existed:
            set_fields["content_format"] = "legacy_json"
            set_fields["schema_version"] = 1
            set_fields["approval_status"] = "draft"

        saved = self._col.find_one_and_update(
            {
                "note_id": note_id,
                "content_format": "html_package",
                "html_package.revision": int(expected_revision),
            },
            {
                "$set": set_fields,
                "$unset": {"html_package": ""},
            },
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
        if not saved:
            raise RuntimeError(
                f"Concurrent modification detected during first-activation rollback of '{note_id}'; "
                f"expected revision {expected_revision}."
            )
        return dict(saved)

    def delete(self, note_id: str) -> bool:
        res = self._col.delete_one({"note_id": note_id})
        return res.deleted_count > 0
