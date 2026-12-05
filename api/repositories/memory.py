"""In-memory repository adapter wrapping api.core.database.InMemoryStore."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from api.core.database import InMemoryStore
from api.repositories.base import RepositoryBundle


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
            sub, email, display_name, avatar_url=avatar_url, is_special=is_special
        )
        user["batch_year"] = batch_info.get("batch_year")
        user["year_of_study"] = batch_info.get("year_of_study")
        user["max_allowed_term"] = batch_info.get("max_allowed_term")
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

    def create_session(self, user_id: str, refresh_hash: str, expires_at: datetime) -> None:
        self._store.create_session(user_id, refresh_hash, expires_at)

    def get_active_session(self, refresh_hash: str) -> Optional[dict]:
        return self._store.get_active_session(refresh_hash)

    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> bool:
        return self._store.rotate_session(old_hash, new_hash, new_expires)

    def revoke_session(self, refresh_hash: str) -> None:
        self._store.revoke_session(refresh_hash)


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

    def exists(self, note_id: str) -> bool:
        return self._store.get_note(note_id) is not None

    def create(self, note_data: dict) -> dict:
        note_id = note_data["note_id"]
        if self._store.get_note(note_id):
            raise KeyError(note_id)
        return dict(self._store.save_note(dict(note_data)))

    def upsert(self, note_id: str, note_data: dict) -> dict:
        payload = dict(note_data)
        payload["note_id"] = note_id
        return dict(self._store.save_note(payload))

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
            if not c:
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
        items.sort(key=lambda x: x.get("updated_at") or x.get("created_at") or "", reverse=True)
        return items

    def resolve_moderation(self, comment_id: str, action: str) -> dict:
        c = self._store.get_comment_by_id(comment_id)
        if not c:
            raise KeyError(comment_id)
        if action == "approve":
            c["status"] = "published"
            c["reported_by"] = []
            c["report_history"] = []
            c["moderation_reasons"] = []
        elif action == "delete":
            c["status"] = "deleted"
            c["content"] = "[Deleted]"
        else:
            raise ValueError(action)
        c["updated_at"] = datetime.now(timezone.utc).isoformat()
        return dict(c)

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

    def save_attempt(self, user_id: str, note_id: str, data: dict) -> dict:
        return self._store.save_quiz_attempt(user_id, note_id, data)

    def delete_attempt(self, user_id: str, note_id: str) -> bool:
        return self._store.delete_quiz_attempt(user_id, note_id)

    def get_user_stats(self, user_id: str) -> dict:
        return self._store.get_user_quiz_stats(user_id)


class _InMemoryAnnotationsRepo:
    def __init__(self, store: InMemoryStore):
        self._store = store

    def create(self, user_id: str, payload: dict) -> dict:
        import uuid
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).isoformat()
        ann_id = f"ann_{uuid.uuid4().hex[:12]}"
        doc = {
            "id": ann_id,
            "user_id": user_id,
            "lecture_id": payload["lecture_id"],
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
            "collection_id": payload.get("collection_id"),
            "status": "anchored",
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        self._store.annotations[ann_id] = doc
        return dict(doc)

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
        items.sort(key=lambda x: x.get("created_at", ""), reverse=(sort != "oldest"))
        total = len(items)
        sliced = items[max(0, offset) : max(0, offset) + max(1, min(limit, 100))]
        return sliced, total

    def update(self, annotation_id: str, user_id: str, updates: dict) -> Optional[dict]:
        from datetime import datetime, timezone

        doc = self._store.annotations.get(annotation_id)
        if not doc or doc.get("user_id") != user_id:
            return None
        for k, v in updates.items():
            if k != "user_id":
                doc[k] = v
        doc["updated_at"] = datetime.now(timezone.utc).isoformat()
        return dict(doc)

    def delete(self, annotation_id: str, user_id: str) -> bool:
        doc = self._store.annotations.get(annotation_id)
        if not doc or doc.get("user_id") != user_id:
            return False
        del self._store.annotations[annotation_id]
        return True

    def list_collections(self, user_id: str) -> List[dict]:
        cols = [dict(c) for c in self._store.annotation_collections.values() if c.get("user_id") == user_id]
        cols.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return cols

    def create_collection(self, user_id: str, name: str, description: str = "") -> dict:
        import uuid
        from datetime import datetime, timezone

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
