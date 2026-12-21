"""Repository protocol contracts decoupling route handlers from storage engines."""
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Protocol, Set, Tuple


class QuotaExceededError(ValueError):
    """Raised when a user exceeds a configured persistent resource quota."""


class UsersRepository(Protocol):
    def get_by_sub(self, google_sub: str) -> Optional[dict]: ...
    def get_by_id(self, user_id: str) -> Optional[dict]: ...
    def get_by_username(self, username: str) -> Optional[dict]: ...
    def upsert_on_login(
        self,
        sub: str,
        email: str,
        display_name: str,
        avatar_url: Optional[str],
        batch_info: Dict[str, Any],
        is_special: bool,
    ) -> dict: ...
    def update_profile(self, user_id: str, updates: Dict[str, Any]) -> dict: ...
    def delete_cascade(self, user_id: str, raw_id: Any = None) -> None:
        """
        Deletes private user data (user, sessions, bookmarks, quizzes, notifications),
        scrubs user references from comment votes/reports/audit logs,
        deletes leaf comments, and redacts/anonymizes comments that still anchor replies.
        """
        ...
    def list_pending_deletions(self, limit: int = 50) -> List[dict]: ...
    def create_session(
        self,
        user_id: str,
        refresh_hash: str,
        expires_at: datetime,
        absolute_expires_at: Optional[datetime] = None,
    ) -> None: ...
    def get_active_session(self, refresh_hash: str) -> Optional[dict]: ...
    def get_session_by_any_token_hash(self, refresh_hash: str) -> Optional[dict]: ...
    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> bool: ...
    def consume_refresh_session(
        self,
        old_hash: str,
        new_hash: str,
        new_expires: datetime,
        grace_seconds: int = 10,
        revoke_on_replay: bool = True,
    ) -> Tuple[str, Optional[dict]]: ...
    def revoke_session(self, refresh_hash: str) -> None: ...
    def purge_expired_refresh_tokens(self, now_utc: Optional[datetime] = None) -> int: ...


class BookmarksRepository(Protocol):
    def list_for_user(self, user_id: str) -> List[dict]: ...
    def add(self, user_id: str, note_id: str) -> bool: ...
    def remove(self, user_id: str, note_id: str) -> None: ...


class NotesRepository(Protocol):
    def list_notes(
        self,
        max_allowed_term: Optional[int] = None,
        include_drafts: bool = False,
        legacy_published_only: bool = False,
    ) -> List[dict]: ...
    def get_by_id(self, note_id: str) -> Optional[dict]: ...
    def get_access_meta(self, note_id: str) -> Optional[dict]: ...
    def get_quiz_doc(self, note_id: str) -> Optional[dict]: ...
    def get_content_session_meta(self, note_id: str) -> Optional[dict]: ...
    def exists(self, note_id: str) -> bool: ...
    def create(self, note_data: dict) -> dict: ...
    def upsert(self, note_id: str, note_data: dict) -> dict: ...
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
    ) -> Any: ...
    def rollback_html_package_version(
        self,
        note_id: str,
        version: int,
        *,
        actor: str,
        now_iso: str,
        expected_revision: Optional[int] = None,
    ) -> dict: ...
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
    ) -> dict: ...
    def delete(self, note_id: str) -> bool: ...


class CommentsRepository(Protocol):
    def list_for_note(self, note_id: str, sort: str = "top") -> List[dict]: ...
    def list_for_note_paginated(
        self,
        note_id: str,
        sort: str = "top",
        limit: int = 20,
        cursor: Optional[str] = None,
        reply_preview_limit: int = 3,
        target_comment_id: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]: ...
    def list_replies_paginated(
        self,
        note_id: str,
        parent_id: str,
        limit: int = 20,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]: ...
    def get_by_id(self, comment_id: str) -> Optional[dict]: ...
    def create(
        self,
        note_id: str,
        user_id: str,
        content: str,
        parent_id: Optional[str],
        status: str,
        moderation_reasons: List[str],
    ) -> dict: ...
    def vote(self, comment_id: str, user_id: str, action: str) -> Optional[Tuple[Optional[str], int]]: ...
    def delete(self, comment_id: str, user_id: str, is_privileged: bool = False) -> Optional[str]: ...
    def report(
        self,
        comment_id: str,
        user_id: str,
        reason: str,
        threshold: int,
        window_hours: int,
    ) -> Tuple[dict, bool]: ...
    def list_moderation_queue(self) -> List[dict]: ...
    def list_moderation_queue_paginated(
        self,
        status: Optional[str] = None,
        limit: int = 25,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]: ...
    def resolve_moderation(self, comment_id: str, action: str) -> Optional[dict]: ...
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
    ) -> dict: ...
    def list_audit_logs(self, limit: int = 50) -> List[dict]: ...
    def list_audit_logs_paginated(
        self,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]: ...
    def get_user_comment_stats(
        self,
        user_id: str,
        accessible_note_ids: Optional[Set[str]] = None,
        published_note_ids: Optional[Set[str]] = None,
        viewer_max_term: Optional[int] = None,
        viewer_is_elevated: bool = False,
    ) -> Tuple[int, int, List[dict]]: ...


class NotificationsRepository(Protocol):
    def create(
        self,
        user_id: str,
        notif_type: str,
        title: str,
        message: str,
        link: Optional[str] = None,
    ) -> None: ...
    def create_many(self, notifications: List[dict]) -> None: ...
    def list_for_user(self, user_id: str, limit: int = 20) -> Tuple[List[dict], int]: ...
    def mark_read(self, notif_id: str, user_id: str) -> bool: ...
    def mark_all_read(self, user_id: str) -> int: ...


class QuizzesRepository(Protocol):
    def get_attempt(self, user_id: str, note_id: str) -> Optional[dict]: ...
    def save_attempt(
        self,
        user_id: str,
        note_id: str,
        data: dict,
        expected_revision: Optional[int] = None,
    ) -> dict: ...
    def delete_attempt(self, user_id: str, note_id: str) -> bool: ...
    def get_user_stats(self, user_id: str) -> dict: ...


class AnnotationsRepository(Protocol):
    def create(
        self,
        user_id: str,
        payload: dict,
        *,
        max_per_user: Optional[int] = None,
        max_per_lecture: Optional[int] = None,
    ) -> dict: ...
    def count_for_user(self, user_id: str, lecture_id: Optional[str] = None) -> int: ...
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
    ) -> Tuple[List[dict], int]: ...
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
    ) -> Tuple[List[dict], Optional[int], Optional[str], bool]: ...
    def update(self, annotation_id: str, user_id: str, updates: dict) -> Optional[dict]: ...
    def delete(self, annotation_id: str, user_id: str) -> bool: ...
    def get_collection(self, collection_id: str, user_id: str) -> Optional[dict]: ...
    def count_collections(self, user_id: str) -> int: ...
    def list_collections(self, user_id: str) -> List[dict]: ...
    def create_collection(
        self,
        user_id: str,
        name: str,
        description: str = "",
        *,
        max_collections: Optional[int] = None,
    ) -> dict: ...
    def delete_collection(self, collection_id: str, user_id: str) -> bool: ...


@dataclass
class RepositoryBundle:
    """Aggregates all domain repositories for a single persistence backend."""
    users: UsersRepository
    bookmarks: BookmarksRepository
    notes: NotesRepository
    comments: CommentsRepository
    notifications: NotificationsRepository
    quizzes: QuizzesRepository
    annotations: AnnotationsRepository
