"""In-memory repository adapter wrapping api.core.database.InMemoryStore."""
import copy
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from api.core.database import InMemoryStore
from api.repositories.base import QuotaExceededError, RepositoryBundle
from api.repositories.pagination import (
    annotation_cursor_scope,
    decode_keyset_cursor,
    encode_keyset_cursor,
)


class _InMemoryUsersRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def get_by_sub(self, google_sub: str) -> Optional[dict]:
        user = self._store.get_user_by_sub(google_sub)
        if user:
            user = dict(user)
            user["user_id"] = str(user["_id"])
        return user

    def get_by_id(self, user_id: str) -> Optional[dict]:
        user = self._store.get_user_by_id(user_id)
        if user:
            user = dict(user)
            user["user_id"] = str(user["_id"])
        return user

    def get_by_username(self, username: str) -> Optional[dict]:
        clean = username.strip().lower()
        for u in self._store.users.values():
            if u.get("username", "").lower() == clean:
                out = dict(u)
                out["user_id"] = str(out["_id"])
                return out
        return None

    def upsert_on_login(
        self,
        sub: str,
        email: str,
        display_name: str,
        avatar_url: Optional[str],
        batch_info: Dict[str, Any],
        is_special: bool,
    ) -> dict:
        user = self._store.upsert_user(
            sub,
            email,
            display_name,
            avatar_url=avatar_url,
            is_special=is_special,
            batch_info=batch_info,
        )
        out = dict(user)
        out["user_id"] = str(out["_id"])
        return out

    def update_profile(self, user_id: str, updates: Dict[str, Any]) -> dict:
        updated = self._store.update_user_profile(user_id, updates)
        out = dict(updated)
        out["user_id"] = str(out["_id"])
        return out

    def delete_cascade(self, user_id: str, raw_id: Any = None) -> None:
        self._store.delete_user(user_id)

    def create_session(
        self,
        user_id: str,
        refresh_hash: str,
        expires_at: datetime,
        absolute_expires_at: Optional[datetime] = None,
    ) -> None:
        self._store.create_session(
            user_id, refresh_hash, expires_at, absolute_expires_at=absolute_expires_at
        )

    def get_active_session(self, refresh_hash: str) -> Optional[dict]:
        return self._store.get_active_session(refresh_hash)

    def get_session_by_any_token_hash(self, refresh_hash: str) -> Optional[dict]:
        return self._store.get_session_by_any_token_hash(refresh_hash)

    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> bool:
        return self._store.rotate_session(old_hash, new_hash, new_expires)

    def consume_refresh_session(
        self,
        old_hash: str,
        new_hash: str,
        new_expires: datetime,
        grace_seconds: int = 10,
        revoke_on_replay: bool = True,
    ) -> Tuple[str, Optional[dict]]:
        return self._store.consume_refresh_session(
            old_hash,
            new_hash,
            new_expires,
            grace_seconds=grace_seconds,
            revoke_on_replay=revoke_on_replay,
        )

    def revoke_session(self, refresh_hash: str) -> None:
        self._store.revoke_session(refresh_hash)

    def purge_expired_refresh_tokens(self, now_utc: Optional[datetime] = None) -> int:
        return self._store.purge_expired_refresh_tokens(now_utc=now_utc)

    def list_pending_deletions(self, limit: int = 50) -> List[dict]:
        safe_limit = max(1, min(int(limit), 500))
        with self._store._user_lock:
            pending = [
                {
                    "_id": uid,
                    "user_id": uid,
                    "status": doc.get("status"),
                    "deletion_started_at": doc.get("deletion_started_at"),
                }
                for uid, doc in self._store.users.items()
                if doc.get("status") == "deletion_pending"
            ]
        pending.sort(key=lambda d: (d.get("deletion_started_at") or "", d["user_id"]))
        return pending[:safe_limit]


class _InMemoryBookmarksRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def list_for_user(self, user_id: str) -> List[dict]:
        return self._store.get_bookmarks(user_id)

    def add(self, user_id: str, note_id: str) -> bool:
        return self._store.add_bookmark(user_id, note_id)

    def remove(self, user_id: str, note_id: str) -> None:
        self._store.remove_bookmark(user_id, note_id)


class _InMemoryNotesRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def list_notes(
        self,
        max_allowed_term: Optional[int] = None,
        include_drafts: bool = False,
        legacy_published_only: bool = False,
    ) -> List[dict]:
        if legacy_published_only:
            return [
                dict(n)
                for n in self._store.notes.values()
                if n.get("status") == "published"
            ]
        return self._store.list_notes(
            max_allowed_term=max_allowed_term,
            include_drafts=include_drafts,
        )

    def get_by_id(self, note_id: str) -> Optional[dict]:
        doc = self._store.get_note(note_id)
        return dict(doc) if doc else None

    def get_access_meta(self, note_id: str) -> Optional[dict]:
        doc = self._store.get_note(note_id)
        if not doc:
            return None
        meta = {
            "note_id": doc.get("note_id", note_id),
            "approval_status": doc.get("approval_status", "approved"),
        }
        if "term" in doc:
            meta["term"] = doc["term"]
        if "term_number" in doc:
            meta["term_number"] = doc["term_number"]
        return meta

    def get_quiz_doc(self, note_id: str) -> Optional[dict]:
        doc = self._store.get_note(note_id)
        if not doc:
            return None
        quiz_doc: Dict[str, Any] = {
            "note_id": doc.get("note_id", note_id),
            "approval_status": doc.get("approval_status", "approved"),
        }
        for field in ("term", "term_number", "topic_title", "quiz"):
            if field in doc:
                quiz_doc[field] = doc[field]
        return quiz_doc

    def get_content_session_meta(self, note_id: str) -> Optional[dict]:
        doc = self._store.get_note(note_id)
        if not doc:
            return None
        meta: Dict[str, Any] = {
            "note_id": doc.get("note_id", note_id),
            "approval_status": doc.get("approval_status", "approved"),
        }
        for field in ("term", "term_number", "content_format", "html_package"):
            if field in doc:
                meta[field] = doc[field]
        return meta

    def exists(self, note_id: str) -> bool:
        return self._store.get_note(note_id) is not None

    def create(self, note_data: dict) -> dict:
        note_id = note_data["note_id"]
        if self._store.get_note(note_id):
            raise KeyError(note_id)
        return dict(self._store.save_note(dict(note_data)))

    def upsert(self, note_id: str, note_data: dict) -> dict:
        with self._store._note_lock:
            existing = self._store.get_note(note_id)
            payload = dict(note_data)
            payload["note_id"] = note_id
            if existing is not None:
                merged = copy.deepcopy(existing)
                merged.update(payload)
                if "html_package" not in payload and existing.get("html_package") is not None:
                    merged["html_package"] = copy.deepcopy(existing["html_package"])
                if "content_format" not in payload and existing.get("content_format"):
                    merged["content_format"] = existing["content_format"]
                if "schema_version" not in payload:
                    merged["schema_version"] = existing.get("schema_version", 1)
                else:
                    merged["schema_version"] = max(
                        int(existing.get("schema_version", 1)),
                        int(payload["schema_version"]),
                    )
                return copy.deepcopy(self._store.save_note(merged))
            payload.setdefault("schema_version", 1)
            payload.setdefault("content_format", "legacy_json")
            return copy.deepcopy(self._store.save_note(payload))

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
        with self._store._note_lock:
            raw_existing = self._store.get_note(note_id)
            existing = copy.deepcopy(raw_existing or {})
            existing_pkg = existing.get("html_package") or None
            if raw_existing is None:
                prev_state = {
                    "note_existed": False,
                    "had_html_package": False,
                    "previous_version": None,
                    "previous_revision": None,
                    "previous_content_format": None,
                    "previous_schema_version": None,
                }
            elif existing_pkg is None:
                prev_state = {
                    "note_existed": True,
                    "had_html_package": False,
                    "previous_version": None,
                    "previous_revision": None,
                    "previous_content_format": existing.get("content_format", "legacy_json"),
                    "previous_schema_version": int(existing.get("schema_version") or 1),
                }
            else:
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

            versions = list((existing_pkg or {}).get("versions") or [])
            matched = next((v for v in versions if int(v.get("version", -1)) == target_version), None)
            if matched is not None:
                if matched.get("checksum") != version_entry["checksum"]:
                    raise ValueError(
                        f"Version {target_version} is already registered for '{note_id}' with a different checksum."
                    )
                versions_list = versions
            else:
                versions_list = [*versions, dict(version_entry)]

            updated_doc = dict(existing)
            updated_doc.pop("_id", None)
            updated_doc.update(
                {
                    "schema_version": 2,
                    "note_id": note_id,
                    "term": term,
                    "term_number": term_number,
                    "subject_code": subject_code,
                    "topic_title": topic_title,
                    "tags": existing.get("tags", []),
                    "learning_objectives": existing.get("learning_objectives", []),
                    "summary": existing.get("summary", ""),
                    "key_takeaways": existing.get("key_takeaways", []),
                    "sections": existing.get("sections", []),
                    "approval_status": existing.get("approval_status", "approved"),
                    "content_format": "html_package",
                    "html_package": {
                        "current_version": target_version,
                        "storage_prefix": version_entry["storage_prefix"],
                        "entry_file": version_entry["entry_file"],
                        "content_checksum": version_entry["checksum"],
                        "bridge_protocol_version": int(version_entry["bridge_protocol_version"]),
                        "published_at": now_iso,
                        "published_by": actor,
                        "revision": int((existing_pkg or {}).get("revision") or 0) + 1,
                        "versions": versions_list,
                    },
                    "last_updated": now_iso,
                }
            )
            saved_doc = copy.deepcopy(self._store.save_note(updated_doc))
            return (saved_doc, prev_state) if return_transition else saved_doc

    def rollback_html_package_version(
        self,
        note_id: str,
        version: int,
        *,
        actor: str,
        now_iso: str,
        expected_revision: Optional[int] = None,
    ) -> dict:
        with self._store._note_lock:
            existing = self._store.get_note(note_id)
            if not existing:
                raise KeyError(note_id)
            if existing.get("content_format") != "html_package" or not existing.get("html_package"):
                raise ValueError("Lecture does not have an HTML package to roll back.")
            updated_doc = copy.deepcopy(existing)
            pkg = updated_doc["html_package"]
            if expected_revision is not None:
                current_rev = pkg.get("revision")
                if current_rev is None or int(current_rev) != int(expected_revision):
                    raise RuntimeError(
                        f"Concurrent modification detected during rollback of '{note_id}'; "
                        f"expected revision {expected_revision}, found {current_rev}."
                    )
            versions = pkg.get("versions") or []
            target = next((v for v in versions if int(v.get("version", -1)) == version), None)
            if not target:
                raise LookupError(f"Version {version} not found in lecture version history.")

            pkg["current_version"] = version
            pkg["storage_prefix"] = target["storage_prefix"]
            pkg["content_checksum"] = target["checksum"]
            pkg["entry_file"] = target.get("entry_file", "index.html")
            pkg["bridge_protocol_version"] = int(target.get("bridge_protocol_version", 1))
            pkg["published_at"] = now_iso
            pkg["published_by"] = actor
            pkg["revision"] = int(pkg.get("revision") or 0) + 1
            updated_doc["last_updated"] = now_iso
            return copy.deepcopy(self._store.save_note(updated_doc))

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
        with self._store._note_lock:
            existing = self._store.get_note(note_id)
            if not existing:
                raise KeyError(note_id)
            if existing.get("content_format") != "html_package" or not existing.get("html_package"):
                raise ValueError("Lecture does not have an HTML package to deactivate.")
            updated_doc = copy.deepcopy(existing)
            pkg = updated_doc["html_package"]
            current_rev = pkg.get("revision")
            if current_rev is None or int(current_rev) != int(expected_revision):
                raise RuntimeError(
                    f"Concurrent modification detected during first-activation rollback of '{note_id}'; "
                    f"expected revision {expected_revision}, found {current_rev}."
                )
            updated_doc.pop("html_package", None)
            if note_existed:
                updated_doc["content_format"] = previous_content_format or "legacy_json"
                updated_doc["schema_version"] = int(previous_schema_version or 1)
            else:
                updated_doc["content_format"] = "legacy_json"
                updated_doc["schema_version"] = 1
                updated_doc["approval_status"] = "draft"
            updated_doc["last_updated"] = now_iso
            return copy.deepcopy(self._store.save_note(updated_doc))

    def delete(self, note_id: str) -> bool:
        return self._store.delete_note(note_id)


class _InMemoryCommentsRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def list_for_note(self, note_id: str, sort: str = "top") -> List[dict]:
        return self._store.get_comments_for_note(note_id, sort=sort)

    def list_for_note_paginated(
        self,
        note_id: str,
        sort: str = "top",
        limit: int = 20,
        cursor: Optional[str] = None,
        reply_preview_limit: int = 3,
        target_comment_id: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        return self._store.get_comments_for_note_paginated(
            note_id,
            sort=sort,
            limit=limit,
            cursor=cursor,
            reply_preview_limit=reply_preview_limit,
            target_comment_id=target_comment_id,
        )

    def list_replies_paginated(
        self,
        note_id: str,
        parent_id: str,
        limit: int = 20,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        return self._store.get_replies_paginated(
            note_id,
            parent_id=parent_id,
            limit=limit,
            cursor=cursor,
        )

    def get_by_id(self, comment_id: str) -> Optional[dict]:
        doc = self._store.get_comment_by_id(comment_id)
        return dict(doc) if doc else None

    def create(
        self,
        note_id: str,
        user_id: str,
        content: str,
        parent_id: Optional[str],
        status: str,
        moderation_reasons: List[str],
    ) -> dict:
        return dict(
            self._store.add_comment(
                note_id,
                user_id,
                content,
                parent_id=parent_id,
                status=status,
                moderation_reasons=moderation_reasons,
                reported_by=[],
            )
        )

    def vote(self, comment_id: str, user_id: str, action: str) -> Optional[Tuple[Optional[str], int]]:
        res = self._store.vote_comment(comment_id, user_id, action)
        if res is None:
            return None
        if isinstance(res, tuple):
            return res
        score = res.get("score", 0)
        if user_id in res.get("upvoted_by", []):
            return ("upvote", score)
        if user_id in res.get("downvoted_by", []):
            return ("downvote", score)
        return (None, score)

    def delete(self, comment_id: str, user_id: str, is_privileged: bool = False) -> Optional[str]:
        return self._store.delete_comment(comment_id, user_id, is_admin=is_privileged)

    def report(
        self,
        comment_id: str,
        user_id: str,
        reason: str,
        threshold: int,
        window_hours: int,
    ) -> Tuple[dict, bool]:
        with self._store._comment_lock:
            c = self._store.get_comment_by_id(comment_id)
            if not c or c.get("status", "published") not in ("published", "reported"):
                raise KeyError(comment_id)

            was_quarantined = c.get("status") == "quarantined"
            if user_id not in c.get("reported_by", []):
                c.setdefault("reported_by", []).append(user_id)
                if reason not in c.setdefault("moderation_reasons", []):
                    c["moderation_reasons"].append(reason)
                now_utc = datetime.now(timezone.utc)
                now_str = now_utc.isoformat()
                c.setdefault("report_history", []).append({
                    "user_id": user_id,
                    "reason": reason,
                    "reported_at": now_str,
                })

                cutoff = now_utc - timedelta(hours=window_hours)
                recent_unique = set()
                for r in c.get("report_history", []):
                    try:
                        r_dt = datetime.fromisoformat(r["reported_at"])
                        if r_dt.tzinfo is None:
                            r_dt = r_dt.replace(tzinfo=timezone.utc)
                        if r_dt >= cutoff and r.get("user_id"):
                            recent_unique.add(r["user_id"])
                    except Exception:
                        pass

                if len(recent_unique) >= threshold:
                    c["status"] = "quarantined"
                    quarantine_reason = f"auto_quarantine: {len(recent_unique)} distinct reports within {window_hours}h"
                    if quarantine_reason not in c["moderation_reasons"]:
                        c["moderation_reasons"].append(quarantine_reason)
                elif c.get("status", "published") == "published":
                    c["status"] = "reported"

                c["updated_at"] = now_str

            newly_quarantined = (not was_quarantined) and (c.get("status") == "quarantined")
            return dict(c), newly_quarantined

    def list_moderation_queue(self) -> List[dict]:
        items = []
        for c in self._store.get_moderation_queue():
            item = dict(c)
            author = self._store.get_user_by_id(item.get("user_id", ""))
            if author:
                item["username"] = author.get("username") or item.get("username")
                item["avatar_url"] = author.get("avatar_url") or item.get("avatar_url")
                item["author_role"] = author.get("role", "student")
            items.append(item)
        items.sort(
            key=lambda x: (x.get("updated_at") or x.get("created_at") or "", x.get("created_at") or "", x.get("id") or ""),
            reverse=True,
        )
        return items

    def list_moderation_queue_paginated(
        self,
        status: Optional[str] = None,
        limit: int = 25,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]:
        items = self.list_moderation_queue()
        if status in ("reported", "quarantined"):
            items = [i for i in items if i.get("status") == status]
        total = len(items)
        safe_limit = max(1, min(limit, 100))
        scope = f"modq:{status or 'all'}"
        if cursor:
            c_data = decode_keyset_cursor(cursor, scope)
            c_key = (str(c_data.get("u") or ""), str(c_data.get("c") or ""), str(c_data.get("id") or ""))
            items = [
                i
                for i in items
                if (i.get("updated_at") or i.get("created_at") or "", i.get("created_at") or "", i.get("id") or "")
                < c_key
            ]
        has_more = len(items) > safe_limit
        page = items[:safe_limit]
        next_cursor = (
            encode_keyset_cursor(
                scope,
                {
                    "u": str(page[-1].get("updated_at") or page[-1].get("created_at") or ""),
                    "c": str(page[-1].get("created_at") or ""),
                    "id": str(page[-1].get("id") or ""),
                },
            )
            if has_more and page
            else None
        )
        return page, total, next_cursor, has_more

    def resolve_moderation(self, comment_id: str, action: str) -> Optional[dict]:
        return self._store.resolve_moderation(comment_id, action)

    def add_audit_log(
        self,
        action: str,
        comment_id: str,
        moderator_id: str,
        moderator_name: str,
        moderator_role: str,
        note_id: Optional[str] = None,
        comment_content: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        return self._store.add_audit_log(
            action=action,
            comment_id=comment_id,
            moderator_id=moderator_id,
            moderator_name=moderator_name,
            moderator_role=moderator_role,
            note_id=note_id,
            comment_content=comment_content,
            reason=reason,
        )

    def list_audit_logs(self, limit: int = 50) -> List[dict]:
        return self._store.get_audit_logs(limit=limit)

    def list_audit_logs_paginated(
        self,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]:
        all_logs = sorted(
            [dict(e) for e in self._store.audit_logs],
            key=lambda x: (x.get("created_at") or "", x.get("id") or ""),
            reverse=True,
        )
        total = len(all_logs)
        safe_limit = max(1, min(limit, 100))
        if cursor:
            c_data = decode_keyset_cursor(cursor, "modlog")
            c_key = (str(c_data.get("c") or ""), str(c_data.get("id") or ""))
            all_logs = [
                e for e in all_logs if (e.get("created_at") or "", e.get("id") or "") < c_key
            ]
        has_more = len(all_logs) > safe_limit
        page = all_logs[:safe_limit]
        next_cursor = (
            encode_keyset_cursor("modlog", {"c": str(page[-1].get("created_at") or ""), "id": str(page[-1].get("id") or "")})
            if has_more and page
            else None
        )
        return page, total, next_cursor, has_more

    def get_user_comment_stats(
        self,
        user_id: str,
        accessible_note_ids: Optional[Set[str]] = None,
        published_note_ids: Optional[Set[str]] = None,
        viewer_max_term: Optional[int] = None,
        viewer_is_elevated: bool = False,
    ) -> Tuple[int, int, List[dict]]:
        if published_note_ids is None:
            published_note_ids = {
                (n.get("note_id") or "").strip().lower()
                for n in self._store.list_notes(max_allowed_term=None, include_drafts=False)
                if n.get("note_id")
            }
        if accessible_note_ids is None:
            accessible_note_ids = {
                (n.get("note_id") or "").strip().lower()
                for n in self._store.list_notes(
                    max_allowed_term=None if viewer_is_elevated else viewer_max_term,
                    include_drafts=viewer_is_elevated,
                )
                if n.get("note_id")
            }
        comments = [
            c for c in self._store.comments.values()
            if c.get("user_id") == user_id and c.get("status") == "published"
        ]
        comments.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        published_comments = [
            c for c in comments
            if (c.get("note_id") or "").strip().lower() in published_note_ids
        ]
        total_comments = len(published_comments)
        total_upvotes = sum(c.get("score", 0) for c in published_comments)
        visible_comments = [
            c for c in comments
            if (c.get("note_id") or "").strip().lower() in accessible_note_ids
        ]
        recent = [
            {
                "id": str(c.get("_id") or c.get("id")),
                "note_id": c.get("note_id", "general"),
                "content": c.get("content", "")[:120],
                "score": c.get("score", 0),
                "created_at": c.get("created_at", ""),
            }
            for c in visible_comments[:5]
        ]
        return total_comments, total_upvotes, recent


class _InMemoryNotificationsRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def create(
        self,
        user_id: str,
        notif_type: str,
        title: str,
        message: str,
        link: Optional[str] = None,
    ) -> None:
        self._store.add_notification(user_id, notif_type, title, message, link)

    def create_many(self, notifications: List[dict]) -> None:
        for item in notifications:
            self._store.add_notification(
                item["user_id"],
                item["notif_type"],
                item["title"],
                item["message"],
                item.get("link"),
            )

    def list_for_user(self, user_id: str, limit: int = 20) -> Tuple[List[dict], int]:
        items = self._store.get_notifications(user_id, limit=limit)
        unread = self._store.get_unread_notification_count(user_id)
        return items, unread

    def mark_read(self, notif_id: str, user_id: str) -> bool:
        return self._store.mark_notification_read(notif_id, user_id)

    def mark_all_read(self, user_id: str) -> int:
        return self._store.mark_all_notifications_read(user_id)


class _InMemoryQuizzesRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def get_attempt(self, user_id: str, note_id: str) -> Optional[dict]:
        return self._store.get_quiz_attempt(user_id, note_id)

    def save_attempt(
        self,
        user_id: str,
        note_id: str,
        data: dict,
        expected_revision: Optional[int] = None,
    ) -> dict:
        return self._store.save_quiz_attempt(
            user_id, note_id, data, expected_revision=expected_revision
        )

    def delete_attempt(self, user_id: str, note_id: str) -> bool:
        return self._store.delete_quiz_attempt(user_id, note_id)

    def get_user_stats(self, user_id: str) -> dict:
        return self._store.get_user_quiz_stats(user_id)


class _InMemoryAnnotationsRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def _enforce_collection_ownership(self, collection_id: Optional[str], user_id: str) -> None:
        if collection_id is None:
            return
        col = self._store.annotation_collections.get(collection_id)
        if not col or col.get("user_id") != user_id:
            raise LookupError("Collection not found.")

    def count_for_user(self, user_id: str, lecture_id: Optional[str] = None) -> int:
        with self._store._annotation_lock:
            return sum(
                1
                for a in self._store.annotations.values()
                if a.get("user_id") == user_id
                and (lecture_id is None or a.get("lecture_id") == lecture_id)
            )

    def create(
        self,
        user_id: str,
        payload: dict,
        *,
        max_per_user: Optional[int] = None,
        max_per_lecture: Optional[int] = None,
    ) -> dict:
        import uuid
        from datetime import datetime, timezone

        with self._store._annotation_lock:
            collection_id = payload.get("collection_id")
            self._enforce_collection_ownership(collection_id, user_id)

            lecture_id = payload["lecture_id"]
            if max_per_user is not None:
                total_user = sum(1 for a in self._store.annotations.values() if a.get("user_id") == user_id)
                if total_user >= max_per_user:
                    raise QuotaExceededError(f"Annotation quota exceeded (max {max_per_user} per account).")
            if max_per_lecture is not None:
                total_lec = sum(
                    1
                    for a in self._store.annotations.values()
                    if a.get("user_id") == user_id and a.get("lecture_id") == lecture_id
                )
                if total_lec >= max_per_lecture:
                    raise QuotaExceededError(
                        f"Lecture annotation quota exceeded (max {max_per_lecture} per lecture)."
                    )

            now_iso = datetime.now(timezone.utc).isoformat()
            ann_id = f"ann_{uuid.uuid4().hex[:12]}"
            doc = {
                "id": ann_id,
                "user_id": user_id,
                "lecture_id": lecture_id,
                "source_type": payload.get("source_type", "html_package"),
                "section_id": payload["section_id"],
                "block_id": payload["block_id"],
                "selected_text": payload["selected_text"],
                "prefix": payload.get("prefix", ""),
                "suffix": payload.get("suffix", ""),
                "start_offset": int(payload.get("start_offset", 0)),
                "end_offset": int(payload.get("end_offset", 0)),
                "content_version": int(payload.get("content_version", 1)),
                "color": payload.get("color", "yellow"),
                "note": payload.get("note", ""),
                "tags": list(payload.get("tags", [])),
                "collection_id": collection_id,
                "status": "anchored",
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            self._store.annotations[ann_id] = doc
            return dict(doc)

    def _filter_user_annotations(
        self,
        user_id: str,
        lecture_id: Optional[str] = None,
        q: Optional[str] = None,
        color: Optional[str] = None,
        tag: Optional[str] = None,
        collection_id: Optional[str] = None,
        status: Optional[str] = None,
        has_note: Optional[bool] = None,
        sort: str = "newest",
    ) -> List[dict]:
        with self._store._annotation_lock:
            items = [dict(a) for a in self._store.annotations.values() if a.get("user_id") == user_id]
        if lecture_id:
            items = [a for a in items if a.get("lecture_id") == lecture_id]
        if color:
            items = [a for a in items if a.get("color") == color]
        if tag:
            t_low = tag.strip().lower()
            items = [a for a in items if t_low in (a.get("tags") or [])]
        if collection_id:
            items = [a for a in items if a.get("collection_id") == collection_id]
        if status:
            items = [a for a in items if a.get("status") == status]
        if has_note is True:
            items = [a for a in items if (a.get("note") or "").strip()]
        elif has_note is False:
            items = [a for a in items if not (a.get("note") or "").strip()]
        if q and q.strip():
            needle = q.strip().lower()
            items = [
                a
                for a in items
                if needle in (a.get("selected_text") or "").lower()
                or needle in (a.get("note") or "").lower()
            ]
        items.sort(
            key=lambda x: (x.get("created_at", ""), x.get("id", "")),
            reverse=(sort != "oldest"),
        )
        return items

    def list_for_user(
        self,
        user_id: str,
        lecture_id: Optional[str] = None,
        q: Optional[str] = None,
        color: Optional[str] = None,
        tag: Optional[str] = None,
        collection_id: Optional[str] = None,
        status: Optional[str] = None,
        has_note: Optional[bool] = None,
        sort: str = "newest",
        limit: int = 50,
        offset: int = 0,
    ):
        items = self._filter_user_annotations(
            user_id=user_id,
            lecture_id=lecture_id,
            q=q,
            color=color,
            tag=tag,
            collection_id=collection_id,
            status=status,
            has_note=has_note,
            sort=sort,
        )
        total = len(items)
        start = max(0, offset)
        safe_limit = max(1, min(limit, 100))
        sliced = items[start : start + safe_limit]
        return sliced, total

    def list_for_user_cursor(
        self,
        user_id: str,
        lecture_id: Optional[str] = None,
        q: Optional[str] = None,
        color: Optional[str] = None,
        tag: Optional[str] = None,
        collection_id: Optional[str] = None,
        status: Optional[str] = None,
        has_note: Optional[bool] = None,
        sort: str = "newest",
        limit: int = 50,
        offset: int = 0,
        cursor: Optional[str] = None,
        include_total: Optional[bool] = None,
    ) -> Tuple[List[dict], Optional[int], Optional[str], bool]:
        items = self._filter_user_annotations(
            user_id=user_id,
            lecture_id=lecture_id,
            q=q,
            color=color,
            tag=tag,
            collection_id=collection_id,
            status=status,
            has_note=has_note,
            sort=sort,
        )
        raw_total = len(items)
        should_count = include_total if include_total is not None else (cursor is None)
        total: Optional[int] = raw_total if should_count else None
        safe_limit = max(1, min(limit, 100))
        scope = annotation_cursor_scope(
            user_id=user_id,
            sort=sort,
            lecture_id=lecture_id,
            q=q,
            color=color,
            tag=tag,
            collection_id=collection_id,
            status=status,
            has_note=has_note,
        )
        if cursor:
            c_data = decode_keyset_cursor(cursor, scope)
            c_at = c_data.get("c")
            c_id = c_data.get("id")
            if not isinstance(c_at, str) or not c_at or not isinstance(c_id, str) or not c_id:
                raise ValueError("Invalid pagination cursor payload.")
            c_key = (c_at, c_id)
            if sort == "oldest":
                filtered = [a for a in items if (a.get("created_at", ""), a.get("id", "")) > c_key]
            else:
                filtered = [a for a in items if (a.get("created_at", ""), a.get("id", "")) < c_key]
            has_more = len(filtered) > safe_limit
            page = filtered[:safe_limit]
        else:
            start = max(0, offset)
            has_more = (start + safe_limit) < len(items)
            page = items[start : start + safe_limit]

        next_cursor = (
            encode_keyset_cursor(scope, {"c": page[-1]["created_at"], "id": page[-1]["id"]})
            if has_more and page
            else None
        )
        return page, total, next_cursor, has_more

    def update(self, annotation_id: str, user_id: str, updates: dict) -> Optional[dict]:
        from datetime import datetime, timezone

        with self._store._annotation_lock:
            doc = self._store.annotations.get(annotation_id)
            if not doc or doc.get("user_id") != user_id:
                return None
            if "collection_id" in updates:
                self._enforce_collection_ownership(updates["collection_id"], user_id)
            for k, v in updates.items():
                if k != "user_id":
                    doc[k] = v
            doc["updated_at"] = datetime.now(timezone.utc).isoformat()
            return dict(doc)

    def delete(self, annotation_id: str, user_id: str) -> bool:
        with self._store._annotation_lock:
            doc = self._store.annotations.get(annotation_id)
            if not doc or doc.get("user_id") != user_id:
                return False
            del self._store.annotations[annotation_id]
            return True

    def get_collection(self, collection_id: str, user_id: str) -> Optional[dict]:
        with self._store._annotation_lock:
            col = self._store.annotation_collections.get(collection_id)
            if not col or col.get("user_id") != user_id:
                return None
            return dict(col)

    def count_collections(self, user_id: str) -> int:
        with self._store._annotation_lock:
            return sum(
                1 for c in self._store.annotation_collections.values() if c.get("user_id") == user_id
            )

    def list_collections(self, user_id: str) -> List[dict]:
        cols = [dict(c) for c in self._store.annotation_collections.values() if c.get("user_id") == user_id]
        cols.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return cols

    def create_collection(
        self,
        user_id: str,
        name: str,
        description: str = "",
        *,
        max_collections: Optional[int] = None,
    ) -> dict:
        import uuid
        from datetime import datetime, timezone

        with self._store._annotation_lock:
            if max_collections is not None:
                total = sum(
                    1 for c in self._store.annotation_collections.values() if c.get("user_id") == user_id
                )
                if total >= max_collections:
                    raise QuotaExceededError(
                        f"Collection quota exceeded (max {max_collections} per account)."
                    )
            clean_name = name.strip()
            for existing in self._store.annotation_collections.values():
                if existing.get("user_id") == user_id and existing.get("name", "").lower() == clean_name.lower():
                    raise ValueError("A collection with that name already exists.")
            col_id = f"col_{uuid.uuid4().hex[:12]}"
            doc = {
                "id": col_id,
                "user_id": user_id,
                "name": clean_name,
                "description": description.strip(),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._store.annotation_collections[col_id] = doc
            return dict(doc)

    def delete_collection(self, collection_id: str, user_id: str) -> bool:
        with self._store._annotation_lock:
            col = self._store.annotation_collections.get(collection_id)
            if not col or col.get("user_id") != user_id:
                return False
            del self._store.annotation_collections[collection_id]
            for ann in self._store.annotations.values():
                if ann.get("user_id") == user_id and ann.get("collection_id") == collection_id:
                    ann["collection_id"] = None
            return True


def build_in_memory_repositories(store: InMemoryStore) -> RepositoryBundle:
    """Builds a RepositoryBundle backed by the provided InMemoryStore."""
    return RepositoryBundle(
        users=_InMemoryUsersRepo(store),
        bookmarks=_InMemoryBookmarksRepo(store),
        notes=_InMemoryNotesRepo(store),
        comments=_InMemoryCommentsRepo(store),
        notifications=_InMemoryNotificationsRepo(store),
        quizzes=_InMemoryQuizzesRepo(store),
        annotations=_InMemoryAnnotationsRepo(store),
    )
