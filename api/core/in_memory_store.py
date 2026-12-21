"""In-memory storage engine mirroring MongoDB Atlas collections for local dev and isolated tests."""
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from api.core.config import settings

logger = logging.getLogger("api.core.in_memory_store")


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_effective_abs(doc: dict, now_utc: datetime) -> datetime:
    abs_exp = _as_utc(doc.get("absolute_expires_at"))
    if abs_exp is not None:
        return abs_exp
    abs_days = max(1, int(getattr(settings, "ABSOLUTE_SESSION_EXPIRE_DAYS", 30)))
    created_at = _as_utc(doc.get("created_at"))
    base = created_at if created_at is not None else now_utc
    return base + timedelta(days=abs_days)


def is_special_email(email: Optional[str]) -> bool:
    if not email:
        return False
    raw = getattr(settings, "SPECIAL_EMAILS", "") or os.getenv("SPECIAL_EMAILS", "")
    special_emails = [e.lower().strip() for e in raw.split(",") if e.strip()]
    return email.lower().strip() in special_emails


class InMemoryStore:
    def __init__(self):
        self.users: Dict[str, dict] = {}
        self.sub_to_id: Dict[str, str] = {}
        self.username_to_id: Dict[str, str] = {}
        self.sessions: Dict[str, dict] = {}
        self.sessions_by_id: Dict[str, dict] = {}
        self.refresh_token_history: Dict[str, dict] = {}
        self.bookmarks: Dict[str, dict] = {}       # key: f"{user_id}:{note_id}"
        self.comments: Dict[str, dict] = {}        # key: comment_id
        self.audit_logs: List[dict] = []
        self.notifications: Dict[str, dict] = {}
        self.annotations: Dict[str, dict] = {}
        self.annotation_collections: Dict[str, dict] = {}
        self.quiz_attempts: Dict[str, dict] = {}   # key: f"{user_id}:{note_id}"
        self.notes: Dict[str, dict] = {}           # key: note_id
        self._fixtures_seeded: bool = False
        self._user_lock = threading.Lock()
        self._session_lock = threading.Lock()
        self._comment_lock = threading.Lock()
        self._note_lock = threading.Lock()
        self._annotation_lock = threading.Lock()
        self._quiz_lock = threading.Lock()

    # ---------------------------------------------------------------------------
    # Notes Persistence
    # ---------------------------------------------------------------------------
    def get_note(self, note_id: str) -> Optional[dict]:
        return self.notes.get(note_id)

    def list_notes(
        self,
        max_allowed_term: Optional[int] = None,
        include_drafts: bool = False
    ) -> List[dict]:
        results = []
        for note in self.notes.values():
            status = note.get("approval_status", "approved")
            if not include_drafts and status != "approved":
                continue
            term_num = note.get("term_number", 1)
            if max_allowed_term is not None and term_num > max_allowed_term:
                continue
            lightweight = {
                "schema_version": note.get("schema_version", 1),
                "note_id": note["note_id"],
                "term": note.get("term", f"Term {term_num}"),
                "term_number": term_num,
                "subject_code": note.get("subject_code", ""),
                "topic_title": note.get("topic_title", ""),
                "tags": note.get("tags", []),
                "learning_objectives": note.get("learning_objectives", []),
                "summary": note.get("summary", ""),
                "key_takeaways": note.get("key_takeaways", []),
                "last_updated": note.get("last_updated", ""),
                "approval_status": status,
                "content_format": note.get("content_format", "legacy_json"),
                "html_package": note.get("html_package"),
            }
            results.append(lightweight)

        results.sort(key=lambda x: (x["term_number"], x["subject_code"], x["note_id"]))
        return results

    def save_note(self, note_data: dict) -> dict:
        note_id = note_data["note_id"]
        if "term_number" not in note_data or not note_data["term_number"]:
            term = note_data.get("term", "")
            match = re.search(r"(\d+)", str(term))
            note_data["term_number"] = int(match.group(1)) if match else 1

        self.notes[note_id] = note_data
        return note_data

    def delete_note(self, note_id: str) -> bool:
        if note_id in self.notes:
            del self.notes[note_id]
            return True
        return False

    # ---------------------------------------------------------------------------
    # User Profile & Accounts
    # ---------------------------------------------------------------------------
    def upsert_user(
        self,
        google_sub: str,
        email: str,
        display_name: str,
        avatar_url: Optional[str] = None,
        is_special: bool = False,
        batch_info: Optional[dict] = None,
    ) -> dict:
        now_str = datetime.now(timezone.utc).isoformat()
        effective_special = bool(is_special or is_special_email(email))
        with self._user_lock:
            if google_sub in self.sub_to_id:
                user_id = self.sub_to_id[google_sub]
                user = self.users[user_id]
                if user.get("status") == "deletion_pending":
                    raise ValueError("Account deletion is in progress. Please try again shortly.")
                if user.get("status", "active") != "active":
                    raise PermissionError("Account is disabled. Please contact an administrator.")
                user["email"] = email
                user["display_name"] = display_name
                user.setdefault("active_term", 1)
                user.setdefault("bio", None)
                user["is_special"] = effective_special
                if effective_special:
                    user["role"] = "admin"
                elif not user.get("role"):
                    user["role"] = "student"
                user.setdefault("needs_profile_setup", False)
                if avatar_url and not user.get("avatar_url"):
                    user["avatar_url"] = avatar_url
                if not user.get("username"):
                    base_username = re.sub(r"[^a-zA-Z0-9_]", "_", email.split("@")[0]).lower()[:24]
                    candidate = base_username
                    count = 1
                    while candidate in self.username_to_id and self.username_to_id[candidate] != user_id:
                        candidate = f"{base_username}_{count}"
                        count += 1
                    user["username"] = candidate
                    self.username_to_id[candidate] = user_id
                if batch_info is not None:
                    user["batch_year"] = batch_info.get("batch_year")
                    user["year_of_study"] = batch_info.get("year_of_study")
                    user["max_allowed_term"] = batch_info.get("max_allowed_term")
                user["updated_at"] = now_str
                return dict(user)

            user_id = f"user_{uuid.uuid4().hex[:12]}"
            base_username = re.sub(r"[^a-zA-Z0-9_]", "_", email.split("@")[0]).lower()[:24]
            candidate = base_username
            count = 1
            while candidate in self.username_to_id:
                candidate = f"{base_username}_{count}"
                count += 1

            user = {
                "_id": user_id,
                "google_sub_id": google_sub,
                "email": email,
                "display_name": display_name,
                "username": candidate,
                "role": "admin" if effective_special else "student",
                "token_version": 0,
                "active_term": 1,
                "avatar_url": avatar_url,
                "bio": None,
                "status": "active",
                "is_special": effective_special,
                "needs_profile_setup": effective_special,
                "created_at": now_str,
                "updated_at": now_str
            }
            if batch_info is not None:
                user["batch_year"] = batch_info.get("batch_year")
                user["year_of_study"] = batch_info.get("year_of_study")
                user["max_allowed_term"] = batch_info.get("max_allowed_term")
            self.users[user_id] = user
            self.sub_to_id[google_sub] = user_id
            self.username_to_id[candidate] = user_id
            return dict(user)

    def update_user_profile(self, user_id: str, updates: dict) -> dict:
        with self._user_lock:
            user = self.users.get(user_id)
            if not user:
                raise KeyError("User not found")
            if "display_name" in updates and updates["display_name"] is not None:
                user["display_name"] = updates["display_name"]
            if "username" in updates and updates["username"]:
                new_uname = updates["username"].lower()
                if new_uname in self.username_to_id and self.username_to_id[new_uname] != user_id:
                    raise ValueError("Username already taken")
                old_uname = user.get("username")
                if old_uname and old_uname in self.username_to_id:
                    del self.username_to_id[old_uname]
                self.username_to_id[new_uname] = user_id
                user["username"] = new_uname

            if "active_term" in updates and updates["active_term"] is not None:
                user["active_term"] = int(updates["active_term"])
            if "avatar_url" in updates:
                user["avatar_url"] = updates["avatar_url"]
            if "bio" in updates:
                user["bio"] = updates["bio"]
            if "needs_profile_setup" in updates:
                user["needs_profile_setup"] = updates["needs_profile_setup"]

            user["updated_at"] = datetime.now(timezone.utc).isoformat()
            return user

    def get_user_by_id(self, user_id: str) -> Optional[dict]:
        return self.users.get(user_id)

    def get_user_by_sub(self, google_sub: str) -> Optional[dict]:
        user_id = self.sub_to_id.get(google_sub)
        return self.users.get(user_id) if user_id else None

    def delete_user(self, user_id: str):
        now_str = datetime.now(timezone.utc).isoformat()
        with self._comment_lock:
            current_authored = {
                cid for cid, c in self.comments.items() if c.get("user_id") == user_id
            }

        with self._user_lock:
            user = self.users.get(user_id)
            tombstoned_ids: set[str] = set()
            google_sub_id: Optional[str] = None
            if user:
                user["status"] = "deletion_pending"
                if not user.get("deletion_started_at"):
                    user["deletion_started_at"] = now_str
                user["updated_at"] = now_str
                google_sub_id = user.get("google_sub_id")
                existing_ids = set(user.get("deletion_authored_comment_ids") or [])
                tombstoned_ids = existing_ids | current_authored
                user["deletion_authored_comment_ids"] = sorted(tombstoned_ids)

        if google_sub_id:
            from api.core.security import revoke_all_csrf_tokens_for_sub

            revoke_all_csrf_tokens_for_sub(str(google_sub_id), best_effort=True)

        with self._session_lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v.get("user_id") != user_id}
            self.sessions_by_id = {
                k: v for k, v in self.sessions_by_id.items() if v.get("user_id") != user_id
            }
            self.refresh_token_history = {
                k: v for k, v in self.refresh_token_history.items() if v.get("user_id") != user_id
            }
        self.bookmarks = {k: v for k, v in self.bookmarks.items() if not k.startswith(f"{user_id}:")}
        with self._quiz_lock:
            self.quiz_attempts = {k: v for k, v in self.quiz_attempts.items() if not k.startswith(f"{user_id}:")}
        self.notifications = {k: v for k, v in self.notifications.items() if v.get("user_id") != user_id}
        with self._annotation_lock:
            self.annotations = {k: v for k, v in self.annotations.items() if v.get("user_id") != user_id}
            self.annotation_collections = {
                k: v for k, v in self.annotation_collections.items() if v.get("user_id") != user_id
            }

        # Scrub voter/reporter tracking references from all surviving comments and recompute scores
        with self._comment_lock:
            authored_ids = set(tombstoned_ids)
            for cid, c in self.comments.items():
                if c.get("user_id") == user_id:
                    authored_ids.add(cid)
                vote_changed = False
                if "upvoted_by" in c and user_id in c["upvoted_by"]:
                    c["upvoted_by"] = [uid for uid in c["upvoted_by"] if uid != user_id]
                    vote_changed = True
                if "downvoted_by" in c and user_id in c["downvoted_by"]:
                    c["downvoted_by"] = [uid for uid in c["downvoted_by"] if uid != user_id]
                    vote_changed = True
                if vote_changed:
                    c["score"] = len(c.get("upvoted_by", [])) - len(c.get("downvoted_by", []))
                if "reported_by" in c:
                    c["reported_by"] = [uid for uid in c["reported_by"] if uid != user_id]
                if "report_history" in c:
                    c["report_history"] = [
                        r for r in c["report_history"] if r.get("user_id") != user_id
                    ]

            # Delete leaf comments authored by deleted user (iteratively for self-reply chains)
            while True:
                parent_ids = {
                    c.get("parent_id")
                    for c in self.comments.values()
                    if c.get("parent_id") and c.get("status") != "deleted"
                }
                deletable = [
                    cid
                    for cid in list(self.comments.keys())
                    if cid in authored_ids and cid not in parent_ids
                ]
                if not deletable:
                    break
                for cid in deletable:
                    del self.comments[cid]

            # Anonymize & redact any remaining parent comments that still anchor others' replies
            now_str = datetime.now(timezone.utc).isoformat()
            for cid, c in self.comments.items():
                if cid in authored_ids:
                    c["user_id"] = "[deleted]"
                    c["content"] = "[Deleted]"
                    c["username"] = None
                    c["avatar_url"] = None
                    c["author_role"] = "student"
                    c["reported_by"] = []
                    c["report_history"] = []
                    c["moderation_reasons"] = []
                    if c.get("status") in ("reported", "quarantined"):
                        c["status"] = "published"
                    c["updated_at"] = now_str

        # Anonymize moderator identity & authored comment snippets in audit logs
        for entry in self.audit_logs:
            if entry.get("moderator_id") == user_id:
                entry["moderator_id"] = "[deleted]"
                entry["moderator_name"] = "Deleted User"
            if entry.get("comment_id") in authored_ids:
                entry["comment_content"] = "[Deleted]"

        # Phase 3: Remove the user document only after all cleanup stages succeed
        with self._user_lock:
            if user_id in self.users:
                user = self.users[user_id]
                google_sub_id = user.get("google_sub_id")
                if google_sub_id and google_sub_id in self.sub_to_id:
                    del self.sub_to_id[google_sub_id]
                uname = user.get("username")
                if uname and uname in self.username_to_id:
                    del self.username_to_id[uname]
                del self.users[user_id]

    # ---------------------------------------------------------------------------
    # Sessions & Bookmarks
    # ---------------------------------------------------------------------------
    def create_session(
        self,
        user_id: str,
        refresh_token_hash: str,
        expires_at: datetime,
        absolute_expires_at: Optional[datetime] = None,
    ):
        with self._session_lock:
            now = datetime.now(timezone.utc)
            exp_utc = _as_utc(expires_at) or now
            if absolute_expires_at is not None:
                abs_exp = _as_utc(absolute_expires_at) or exp_utc
            else:
                abs_days = max(1, int(getattr(settings, "ABSOLUTE_SESSION_EXPIRE_DAYS", 30)))
                abs_exp = now + timedelta(days=abs_days)
            clamped_exp = min(exp_utc, abs_exp)
            session_id = f"sess_{uuid.uuid4().hex[:12]}"
            family_id = uuid.uuid4().hex
            sess = {
                "session_id": session_id,
                "_id": session_id,
                "user_id": user_id,
                "family_id": family_id,
                "refresh_token_hash": refresh_token_hash,
                "created_at": now,
                "last_used_at": now,
                "expires_at": clamped_exp,
                "absolute_expires_at": abs_exp,
                "rotation_count": 0,
                "revoked_at": None,
                "revocation_reason": None,
            }
            self.sessions_by_id[session_id] = sess
            self.sessions[refresh_token_hash] = sess

    def get_active_session(self, refresh_token_hash: str) -> Optional[dict]:
        with self._session_lock:
            sess = self.sessions.get(refresh_token_hash)
            if not sess or sess.get("revoked_at") is not None:
                return None
            now = datetime.now(timezone.utc)
            exp = _as_utc(sess.get("expires_at"))
            if exp is not None and exp <= now:
                return None
            effective_abs = _resolve_effective_abs(sess, now)
            if effective_abs <= now:
                return None
            return dict(sess)

    def get_session_by_any_token_hash(self, refresh_token_hash: str) -> Optional[dict]:
        with self._session_lock:
            sess = self.sessions.get(refresh_token_hash)
            if sess is not None:
                return dict(sess)
            hist = self.refresh_token_history.get(refresh_token_hash)
            if hist is not None:
                parent = self.sessions_by_id.get(hist["session_id"])
                return dict(parent) if parent is not None else None
            for candidate in list(self.sessions_by_id.values()) + list(self.sessions.values()):
                if (
                    candidate.get("previous_refresh_token_hash") == refresh_token_hash
                    or refresh_token_hash in (candidate.get("rotated_token_hashes") or [])
                ):
                    return dict(candidate)
            return None

    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> bool:
        outcome, _ = self.consume_refresh_session(
            old_hash, new_hash, new_expires, grace_seconds=0, revoke_on_replay=False
        )
        return outcome == "rotated"

    def consume_refresh_session(
        self,
        old_hash: str,
        new_hash: str,
        new_expires: datetime,
        grace_seconds: int = 10,
        revoke_on_replay: bool = True,
    ) -> Tuple[str, Optional[dict]]:
        with self._session_lock:
            now = datetime.now(timezone.utc)
            new_expires_utc = _as_utc(new_expires) or now
            grace_until = now + timedelta(seconds=max(0, grace_seconds))

            sess = self.sessions.get(old_hash)
            if sess is not None:
                if sess.get("revoked_at") is not None:
                    return "reused", None
                exp = _as_utc(sess.get("expires_at"))
                abs_exp = _resolve_effective_abs(sess, now)
                if (exp is not None and exp <= now) or abs_exp <= now:
                    return "invalid", None

                self.sessions.pop(old_hash)
                family_id = sess.get("family_id") or uuid.uuid4().hex
                clamped_expires = min(new_expires_utc, abs_exp)
                sess_id = sess.get("session_id") or sess.get("_id") or f"sess_{uuid.uuid4().hex[:12]}"
                sess["session_id"] = sess_id
                sess.setdefault("_id", sess_id)
                sess["family_id"] = family_id
                sess["refresh_token_hash"] = new_hash
                sess["previous_refresh_token_hash"] = old_hash
                sess["previous_token_expires_at"] = grace_until
                sess["last_used_at"] = now
                sess["expires_at"] = clamped_expires
                sess["absolute_expires_at"] = abs_exp
                sess["rotation_count"] = int(sess.get("rotation_count") or 0) + 1
                sess.setdefault("revocation_reason", None)
                self.sessions_by_id[sess_id] = sess
                self.sessions[new_hash] = sess
                self.refresh_token_history[old_hash] = {
                    "token_hash": old_hash,
                    "session_id": sess_id,
                    "family_id": family_id,
                    "user_id": sess["user_id"],
                    "rotated_at": now,
                    "grace_expires_at": grace_until,
                    "replaced_by_hash": new_hash,
                    "expires_at": abs_exp,
                }
                return "rotated", dict(sess)

            hist = self.refresh_token_history.get(old_hash)
            if hist is not None:
                candidate = self.sessions_by_id.get(hist["session_id"])
                if candidate is None:
                    return "invalid", None
                if candidate.get("revoked_at") is not None:
                    return "reused", None
                exp = _as_utc(candidate.get("expires_at"))
                abs_exp = _resolve_effective_abs(candidate, now)
                if (exp is not None and exp <= now) or abs_exp <= now:
                    return "invalid", None

                hist_grace = _as_utc(hist.get("grace_expires_at"))
                sess_prev_grace = _as_utc(candidate.get("previous_token_expires_at"))
                if hist_grace is not None and sess_prev_grace is not None:
                    effective_grace = min(hist_grace, sess_prev_grace)
                else:
                    effective_grace = hist_grace or sess_prev_grace

                if (
                    grace_seconds > 0
                    and hist.get("replaced_by_hash") == candidate.get("refresh_token_hash")
                    and effective_grace is not None
                    and now < effective_grace
                ):
                    return "grace", dict(candidate)

                if revoke_on_replay:
                    if candidate.get("revoked_at") is None:
                        candidate["revoked_at"] = now
                        candidate["revocation_reason"] = "replay_detected"
                return "reused", None

            # Read-only legacy fallback for pre-migration sessions without history entries
            for candidate in list(self.sessions_by_id.values()) + list(self.sessions.values()):
                if (
                    candidate.get("previous_refresh_token_hash") == old_hash
                    or old_hash in (candidate.get("rotated_token_hashes") or [])
                ):
                    if candidate.get("revoked_at") is not None:
                        return "reused", None
                    exp = _as_utc(candidate.get("expires_at"))
                    abs_exp = _resolve_effective_abs(candidate, now)
                    if (exp is not None and exp <= now) or abs_exp <= now:
                        return "invalid", None
                    if (
                        candidate.get("previous_refresh_token_hash") == old_hash
                        and grace_seconds > 0
                    ):
                        grace_exp = _as_utc(candidate.get("previous_token_expires_at"))
                        if grace_exp is not None and now < grace_exp:
                            return "grace", dict(candidate)
                    if revoke_on_replay:
                        if candidate.get("revoked_at") is None:
                            candidate["revoked_at"] = now
                            candidate["revocation_reason"] = "replay_detected"
                    return "reused", None

            return "invalid", None

    def revoke_session(self, refresh_token_hash: str):
        with self._session_lock:
            now = datetime.now(timezone.utc)
            sess = self.sessions.get(refresh_token_hash)
            if sess is not None:
                if sess.get("revoked_at") is None:
                    sess["revoked_at"] = now
                    sess["revocation_reason"] = "user_logout"
                return
            hist = self.refresh_token_history.get(refresh_token_hash)
            if hist is not None:
                parent = self.sessions_by_id.get(hist["session_id"])
                if parent is not None and parent.get("revoked_at") is None:
                    parent["revoked_at"] = now
                    parent["revocation_reason"] = "user_logout"
                return
            for candidate in list(self.sessions_by_id.values()) + list(self.sessions.values()):
                if (
                    candidate.get("previous_refresh_token_hash") == refresh_token_hash
                    or refresh_token_hash in (candidate.get("rotated_token_hashes") or [])
                ):
                    if candidate.get("revoked_at") is None:
                        candidate["revoked_at"] = now
                        candidate["revocation_reason"] = "user_logout"
                    return

    def purge_expired_refresh_tokens(self, now_utc: Optional[datetime] = None) -> int:
        with self._session_lock:
            cutoff = _as_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
            expired_sids = set()
            for sid, sess in list(self.sessions_by_id.items()):
                exp = _as_utc(sess.get("expires_at"))
                abs_exp = _as_utc(sess.get("absolute_expires_at"))
                if (exp is not None and exp <= cutoff) or (abs_exp is not None and abs_exp <= cutoff):
                    expired_sids.add(sid)

            deleted_sessions = 0
            for sid in expired_sids:
                sess = self.sessions_by_id.pop(sid, None)
                if sess is not None:
                    deleted_sessions += 1
                    cur_hash = sess.get("refresh_token_hash")
                    if cur_hash and self.sessions.get(cur_hash) is sess:
                        self.sessions.pop(cur_hash, None)

            for tok_hash, sess in list(self.sessions.items()):
                exp = _as_utc(sess.get("expires_at"))
                abs_exp = _as_utc(sess.get("absolute_expires_at"))
                if (exp is not None and exp <= cutoff) or (abs_exp is not None and abs_exp <= cutoff):
                    self.sessions.pop(tok_hash, None)

            deleted_hist = 0
            for tok_hash, hist in list(self.refresh_token_history.items()):
                h_exp = _as_utc(hist.get("expires_at"))
                if hist.get("session_id") in expired_sids or (h_exp is not None and h_exp <= cutoff):
                    self.refresh_token_history.pop(tok_hash, None)
                    deleted_hist += 1

            return deleted_sessions + deleted_hist

    def save_session(self, user_id: str, refresh_token_hash: str, expires_at: datetime):
        self.create_session(user_id, refresh_token_hash, expires_at)

    def get_session(self, refresh_token_hash: str) -> Optional[dict]:
        return self.get_active_session(refresh_token_hash)

    def delete_session(self, refresh_token_hash: str):
        self.revoke_session(refresh_token_hash)

    def add_bookmark(self, user_id: str, note_id: str) -> bool:
        key = f"{user_id}:{note_id}"
        if key in self.bookmarks:
            return False
        self.bookmarks[key] = {
            "user_id": user_id,
            "note_id": note_id,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        return True

    def remove_bookmark(self, user_id: str, note_id: str):
        key = f"{user_id}:{note_id}"
        self.bookmarks.pop(key, None)

    def get_bookmarks(self, user_id: str) -> List[dict]:
        prefix = f"{user_id}:"
        items = [v for k, v in self.bookmarks.items() if k.startswith(prefix)]
        items.sort(key=lambda x: x["created_at"], reverse=True)
        return items

    # ---------------------------------------------------------------------------
    # Comments & Moderation
    # ---------------------------------------------------------------------------
    def add_comment(
        self,
        note_id: str,
        user_id: str,
        content: str,
        parent_id: Optional[str] = None,
        status: str = "published",
        moderation_reasons: Optional[List[str]] = None,
        reported_by: Optional[List[str]] = None,
        **kwargs
    ) -> dict:
        comment_id = f"comm_{uuid.uuid4().hex[:12]}"
        now_str = datetime.now(timezone.utc).isoformat()
        author = self.get_user_by_id(user_id) or {}
        author_role = author.get("role", "student")

        comment = {
            "id": comment_id,
            "_id": comment_id,
            "note_id": note_id,
            "user_id": user_id,
            "content": content,
            "parent_id": parent_id,
            "score": 0,
            "upvoted_by": [],
            "downvoted_by": [],
            "status": status,
            "moderation_reasons": moderation_reasons or [],
            "reported_by": reported_by or [],
            "report_history": [],
            "created_at": now_str,
            "updated_at": now_str,
            "username": author.get("username"),
            "avatar_url": author.get("avatar_url"),
            "author_role": author_role,
        }
        with self._comment_lock:
            self.comments[comment_id] = comment
        return comment

    def get_comments(self, note_id: str, include_quarantined: bool = False) -> List[dict]:
        results = []
        for c in self.comments.values():
            if c.get("note_id") == note_id:
                if c.get("status") in ("published", "reported"):
                    results.append(c)
                elif include_quarantined and c.get("status") == "quarantined":
                    results.append(c)
        results.sort(key=lambda x: x.get("created_at", ""))
        return results

    def get_comments_for_note(self, note_id: str, sort: str = "top") -> List[dict]:
        results = []
        for c in self.comments.values():
            if c.get("note_id") == note_id:
                if c.get("status") in ("published", "reported"):
                    user = self.get_user_by_id(c.get("user_id"))
                    item = dict(c)
                    if user:
                        item["username"] = user.get("username") or item.get("username")
                        item["avatar_url"] = user.get("avatar_url") or item.get("avatar_url")
                        item["author_role"] = user.get("role", "student")
                    else:
                        item.setdefault("author_role", "student")
                    results.append(item)

        if sort == "top":
            results.sort(key=lambda x: (x.get("score", 0), x.get("created_at", "")), reverse=True)
        else:
            results.sort(key=lambda x: x.get("created_at", ""), reverse=True)

        return results

    def _hydrate_comment_author(self, raw_comment: dict) -> dict:
        user = self.get_user_by_id(raw_comment.get("user_id"))
        item = dict(raw_comment)
        if user:
            item["username"] = user.get("username") or item.get("username")
            item["avatar_url"] = user.get("avatar_url") or item.get("avatar_url")
            item["author_role"] = user.get("role", "student")
        else:
            item.setdefault("author_role", "student")
        return item

    def get_comments_for_note_paginated(
        self,
        note_id: str,
        sort: str = "top",
        limit: int = 20,
        cursor: Optional[str] = None,
        reply_preview_limit: int = 3,
        target_comment_id: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        from api.repositories.pagination import decode_comment_cursor, encode_comment_cursor

        visible = [
            c
            for c in self.comments.values()
            if c.get("note_id") == note_id and c.get("status", "published") in ("published", "reported")
        ]
        roots = [c for c in visible if not c.get("parent_id")]

        if sort == "top":
            roots.sort(
                key=lambda x: (x.get("score", 0), x.get("created_at", ""), str(x["id"])),
                reverse=True,
            )
            if cursor:
                c_data = decode_comment_cursor(cursor, "top")
                cursor_key = (c_data["sc"], c_data["c"], c_data["id"])
                roots = [
                    r
                    for r in roots
                    if (r.get("score", 0), r.get("created_at", ""), str(r["id"])) < cursor_key
                ]
        else:
            roots.sort(
                key=lambda x: (x.get("created_at", ""), str(x["id"])),
                reverse=True,
            )
            if cursor:
                c_data = decode_comment_cursor(cursor, "newest")
                cursor_key = (c_data["c"], c_data["id"])
                roots = [
                    r
                    for r in roots
                    if (r.get("created_at", ""), str(r["id"])) < cursor_key
                ]

        has_more = len(roots) > limit
        page_roots = [self._hydrate_comment_author(r) for r in roots[:limit]]
        next_cursor = encode_comment_cursor(sort, page_roots[-1]) if has_more and page_roots else None

        by_parent: Dict[str, List[dict]] = {}
        for c in visible:
            pid = c.get("parent_id")
            if pid:
                by_parent.setdefault(pid, []).append(c)
        for pid in by_parent:
            by_parent[pid].sort(key=lambda x: (x.get("created_at", ""), str(x["id"])))

        loaded_map: Dict[str, int] = {}
        combined: List[dict] = list(page_roots)
        seen_ids = {r["id"] for r in page_roots}

        lvl1_ids: List[str] = []
        for root_id in [r["id"] for r in page_roots]:
            children = by_parent.get(root_id, [])
            preview = children[:reply_preview_limit]
            loaded_map[root_id] = len(preview)
            for child in preview:
                if child["id"] not in seen_ids:
                    seen_ids.add(child["id"])
                    combined.append(self._hydrate_comment_author(child))
                    lvl1_ids.append(child["id"])

        lvl2_limit = min(reply_preview_limit, 2)
        for pid in lvl1_ids:
            children = by_parent.get(pid, [])
            preview = children[:lvl2_limit]
            loaded_map[pid] = len(preview)
            for child in preview:
                if child["id"] not in seen_ids:
                    seen_ids.add(child["id"])
                    combined.append(self._hydrate_comment_author(child))

        # Deep-link ancestor chain inclusion on page 1
        if not cursor and target_comment_id and target_comment_id not in seen_ids:
            visible_by_id = {c["id"]: c for c in visible}
            chain: List[dict] = []
            visited = set()
            curr_id: Optional[str] = target_comment_id
            for _ in range(20):
                if not curr_id or curr_id in seen_ids or curr_id in visited:
                    break
                visited.add(curr_id)
                found = visible_by_id.get(curr_id)
                if not found:
                    chain.clear()
                    break
                chain.append(found)
                curr_id = found.get("parent_id")
            for doc in reversed(chain):
                if doc["id"] not in seen_ids:
                    seen_ids.add(doc["id"])
                    combined.append(self._hydrate_comment_author(doc))
                    pid = doc.get("parent_id")
                    if pid:
                        loaded_map[pid] = loaded_map.get(pid, 0) + 1

        for doc in combined:
            total_children = len(by_parent.get(doc["id"], []))
            doc["reply_count"] = total_children
            doc["has_more_replies"] = total_children > loaded_map.get(doc["id"], 0)

        return combined, next_cursor, has_more

    def get_replies_paginated(
        self,
        note_id: str,
        parent_id: str,
        limit: int = 20,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        from api.repositories.pagination import decode_comment_cursor, encode_comment_cursor

        visible = [
            c
            for c in self.comments.values()
            if c.get("note_id") == note_id and c.get("status", "published") in ("published", "reported")
        ]
        replies = [c for c in visible if c.get("parent_id") == parent_id]
        replies.sort(key=lambda x: (x.get("created_at", ""), str(x["id"])))

        if cursor:
            c_data = decode_comment_cursor(cursor, "replies")
            cursor_key = (c_data["c"], c_data["id"])
            replies = [r for r in replies if (r.get("created_at", ""), str(r["id"])) > cursor_key]

        has_more = len(replies) > limit
        page = [self._hydrate_comment_author(r) for r in replies[:limit]]
        next_cursor = encode_comment_cursor("replies", page[-1]) if has_more and page else None

        child_counts: Dict[str, int] = {}
        for c in visible:
            pid = c.get("parent_id")
            if pid:
                child_counts[pid] = child_counts.get(pid, 0) + 1
        for doc in page:
            cnt = child_counts.get(doc["id"], 0)
            doc["reply_count"] = cnt
            doc["has_more_replies"] = cnt > 0

        return page, next_cursor, has_more

    def get_comment_by_id(self, comment_id: str) -> Optional[dict]:
        return self.comments.get(comment_id)

    def vote_comment(self, comment_id: str, user_id: str, action: str):
        with self._comment_lock:
            c = self.comments.get(comment_id)
            if not c or c.get("status", "published") not in ("published", "reported"):
                return None

            upvoted = set(c.get("upvoted_by", []))
            downvoted = set(c.get("downvoted_by", []))

            if action == "upvote":
                if user_id in upvoted:
                    upvoted.remove(user_id)
                else:
                    upvoted.add(user_id)
                    downvoted.discard(user_id)
            elif action == "downvote":
                if user_id in downvoted:
                    downvoted.remove(user_id)
                else:
                    downvoted.add(user_id)
                    upvoted.discard(user_id)

            c["upvoted_by"] = list(upvoted)
            c["downvoted_by"] = list(downvoted)
            c["score"] = len(upvoted) - len(downvoted)
            c["updated_at"] = datetime.now(timezone.utc).isoformat()

            user_vote = "upvote" if user_id in upvoted else ("downvote" if user_id in downvoted else None)
            return (user_vote, c["score"])

    def delete_comment(self, comment_id: str, user_id: str, is_admin: bool = False) -> Optional[str]:
        with self._comment_lock:
            c = self.comments.get(comment_id)
            if not c:
                return None
            if not is_admin and str(c.get("user_id")) != str(user_id):
                raise PermissionError("You can only delete your own comments.")

            has_children = any(
                reply.get("parent_id") == comment_id and reply.get("status") != "deleted"
                for reply in self.comments.values()
            )
            if has_children:
                now_str = datetime.now(timezone.utc).isoformat()
                c["content"] = "[Deleted]"
                c["updated_at"] = now_str
                return "redacted"
            else:
                del self.comments[comment_id]
                return "deleted"

    def report_comment(self, comment_id: str, user_id: str, reason: str) -> dict:
        with self._comment_lock:
            c = self.comments.get(comment_id)
            if not c or c.get("status", "published") not in ("published", "reported"):
                raise KeyError("Comment not found")
            if user_id not in c.get("reported_by", []):
                c.setdefault("reported_by", []).append(user_id)
                c.setdefault("moderation_reasons", []).append(reason)
                now_str = datetime.now(timezone.utc).isoformat()
                c.setdefault("report_history", []).append({
                    "user_id": user_id,
                    "reason": reason,
                    "reported_at": now_str
                })

                cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.AUTO_QUARANTINE_WINDOW_HOURS)
                recent_count = 0
                for r in c.get("report_history", []):
                    try:
                        r_dt = datetime.fromisoformat(r["reported_at"])
                        if r_dt.tzinfo is None:
                            r_dt = r_dt.replace(tzinfo=timezone.utc)
                        if r_dt >= cutoff:
                            recent_count += 1
                    except Exception:
                        pass

                if recent_count >= settings.AUTO_QUARANTINE_REPORT_THRESHOLD:
                    c["status"] = "quarantined"
                elif c["status"] == "published":
                    c["status"] = "reported"

                c["updated_at"] = now_str
            return c

    def get_moderation_queue(self) -> List[dict]:
        return [c for c in self.comments.values() if c.get("status") in ("quarantined", "reported")]

    def resolve_moderation(self, comment_id: str, action: str) -> Optional[dict]:
        with self._comment_lock:
            c = self.comments.get(comment_id)
            if not c:
                raise KeyError("Comment not found")
            current_status = c.get("status", "published")
            if action == "approve":
                if current_status not in ("reported", "quarantined"):
                    return None
                c["status"] = "published"
                c["reported_by"] = []
                c["report_history"] = []
                c["moderation_reasons"] = []
            elif action == "delete":
                if current_status == "deleted" or c.get("moderated_deleted"):
                    return None
                if current_status not in ("reported", "quarantined", "published"):
                    return None
                has_children = any(
                    other.get("parent_id") == comment_id and other.get("status", "published") != "deleted"
                    for other in self.comments.values()
                )
                c["content"] = "[Deleted]"
                c["reported_by"] = []
                c["report_history"] = []
                c["moderation_reasons"] = []
                if has_children:
                    c["status"] = "published"
                    c["moderated_deleted"] = True
                else:
                    c["status"] = "deleted"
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
        reason: Optional[str] = None
    ) -> dict:
        log_entry = {
            "id": f"audit_{uuid.uuid4().hex[:12]}",
            "action": action,
            "comment_id": comment_id,
            "note_id": note_id,
            "comment_content": (comment_content[:100] + "...") if comment_content and len(comment_content) > 100 else comment_content,
            "moderator_id": moderator_id,
            "moderator_name": moderator_name,
            "moderator_role": moderator_role,
            "reason": reason,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        self.audit_logs.insert(0, log_entry)
        return log_entry

    def get_audit_logs(self, limit: int = 50) -> List[dict]:
        return self.audit_logs[:limit]

    # ---------------------------------------------------------------------------
    # Notifications & Quizzes
    # ---------------------------------------------------------------------------
    def add_notification(
        self,
        user_id: str,
        notif_type: str,
        title: str,
        message: str,
        link: Optional[str] = None,
    ) -> dict:
        notif_id = f"notif_{uuid.uuid4().hex[:12]}"
        notif = {
            "id": notif_id,
            "user_id": user_id,
            "type": notif_type,
            "title": title,
            "message": message,
            "link": link,
            "read": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.notifications[notif_id] = notif
        return notif

    def get_notifications(self, user_id: str, limit: int = 20) -> List[dict]:
        user_notifs = [n for n in self.notifications.values() if n["user_id"] == user_id]
        user_notifs.sort(key=lambda x: x["created_at"], reverse=True)
        return user_notifs[:limit]

    def get_unread_notification_count(self, user_id: str) -> int:
        return sum(1 for n in self.notifications.values() if n["user_id"] == user_id and not n["read"])

    def mark_notification_read(self, notif_id: str, user_id: str) -> bool:
        notif = self.notifications.get(notif_id)
        if notif and notif["user_id"] == user_id:
            notif["read"] = True
            return True
        return False

    def mark_all_notifications_read(self, user_id: str) -> int:
        count = 0
        for n in self.notifications.values():
            if n["user_id"] == user_id and not n["read"]:
                n["read"] = True
                count += 1
        return count

    def get_quiz_attempt(self, user_id: str, note_id: str) -> Optional[dict]:
        key = f"{user_id}:{note_id}"
        return self.quiz_attempts.get(key)

    def save_quiz_attempt(
        self,
        user_id: str,
        note_id: str,
        data: dict,
        expected_revision: Optional[int] = None,
    ) -> dict:
        with self._quiz_lock:
            key = f"{user_id}:{note_id}"
            existing = self.quiz_attempts.get(key)
            current_rev = int(existing.get("revision", 1)) if existing is not None else 0
            if expected_revision is not None and current_rev != expected_revision:
                raise RuntimeError(
                    f"Quiz attempt revision conflict: expected revision {expected_revision}, found {current_rev}."
                )
            next_rev = current_rev + 1
            now_str = datetime.now(timezone.utc).isoformat()
            total_q = data.get("total_questions", 0)
            checked = data.get("checked_questions", {})
            doc = {
                "user_id": user_id,
                "note_id": note_id,
                "selected_answers": data.get("selected_answers", {}),
                "checked_questions": checked,
                "is_completed": data.get("is_completed", False),
                "score": data.get("score", 0),
                "total_questions": total_q,
                "questions_available": data.get("questions_available", total_q),
                "questions_attempted": data.get("questions_attempted", len(checked)),
                "percentage": data.get("percentage", 0),
                "revision": next_rev,
                "updated_at": now_str,
            }
            self.quiz_attempts[key] = doc
            return dict(doc)

    def delete_quiz_attempt(self, user_id: str, note_id: str) -> bool:
        key = f"{user_id}:{note_id}"
        if key in self.quiz_attempts:
            del self.quiz_attempts[key]
            return True
        return False

    def get_user_quiz_stats(self, user_id: str) -> dict:
        user_attempts = [a for a in self.quiz_attempts.values() if a.get("user_id") == user_id]
        total_attempted = len(user_attempts)
        total_completed = sum(1 for a in user_attempts if a.get("is_completed"))
        questions_available = sum(
            a.get("questions_available", a.get("total_questions", 0))
            for a in user_attempts
        )
        questions_attempted = sum(
            a.get("questions_attempted", len(a.get("checked_questions", {}) or {}))
            for a in user_attempts
        )
        total_correct = sum(a.get("score", 0) for a in user_attempts)
        accuracy = round((total_correct / questions_attempted) * 100) if questions_attempted > 0 else 0
        return {
            "quizzes_attempted": total_attempted,
            "quizzes_completed": total_completed,
            "total_questions_answered": questions_attempted,
            "questions_available": questions_available,
            "questions_attempted": questions_attempted,
            "questions_correct": total_correct,
            "total_correct": total_correct,
            "accuracy": accuracy,
        }


in_memory_store = InMemoryStore()
