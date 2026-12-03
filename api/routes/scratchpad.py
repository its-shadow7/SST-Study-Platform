import logging
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from api.core.dependencies import (
    authenticate_and_require_note_access,
    get_current_student,
    require_note_access,
)
from api.core.rate_limiter import enforce_rate_limit
from api.core.security import validate_csrf
from api.core.timing import measure_stage
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.scratchpad import (
    ScratchpadResponse,
    ScratchpadSummaryResponse,
    UpdateScratchpadRequest,
)

logger = logging.getLogger("api.routes.scratchpad")

router = APIRouter(tags=["scratchpad"])


async def check_scratchpad_rate_limit(user_id: str) -> None:
    """Enforces auto-save rate limit: maximum 30 requests per minute per user_id."""
    await enforce_rate_limit(
        limiter_key=f"rate_limit:scratchpad:{user_id}",
        max_requests=30,
        window_seconds=60,
        detail="Too Many Requests: Maximum 30 scratchpad saves per minute allowed.",
    )


@router.get("/api/scratchpads/summary", response_model=ScratchpadSummaryResponse)
def get_scratchpad_summary(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): returns note IDs with non-empty scratchpads."""
    note_ids = repos.scratchpads.list_note_ids_for_user(user["user_id"])
    return ScratchpadSummaryResponse(note_ids=note_ids)


@router.get("/api/notes/{note_id}/scratchpad", response_model=ScratchpadResponse)
def get_scratchpad(
    note_id: str,
    request: Request,
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): checks authz via concurrent user+note meta reads first."""
    user, note = authenticate_and_require_note_access(
        request, note_id, repos, metadata_only=True
    )
    clean_note_id = note["note_id"]
    user_id = user["user_id"]
    with measure_stage("db_wait"):
        doc = repos.scratchpads.get(user_id, clean_note_id)
    if not doc:
        return ScratchpadResponse(
            id=None,
            user_id=user_id,
            note_id=clean_note_id,
            content="",
            updated_at=None,
        )
    return ScratchpadResponse(
        id=doc.get("id"),
        user_id=doc.get("user_id", user_id),
        note_id=doc.get("note_id", clean_note_id),
        content=doc.get("content", ""),
        updated_at=doc.get("updated_at"),
    )


@router.put("/api/notes/{note_id}/scratchpad", response_model=ScratchpadResponse)
async def save_scratchpad(
    note_id: str,
    body: UpdateScratchpadRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """
    Async handler: validates CSRF and note access in threadpool, runs async
    Upstash rate limiting, and persists scratchpad update in threadpool.
    """
    def _validate_and_load():
        validate_csrf(request, expected_sub=user.get("google_sub_id"))
        return require_note_access(note_id, user, repos, metadata_only=True)

    note = await run_in_threadpool(_validate_and_load)
    clean_note_id = note["note_id"]
    user_id = user["user_id"]
    await check_scratchpad_rate_limit(user_id)

    doc = await run_in_threadpool(repos.scratchpads.upsert, user_id, clean_note_id, body.content)
    return ScratchpadResponse(
        id=doc["id"],
        user_id=doc["user_id"],
        note_id=doc["note_id"],
        content=doc.get("content", ""),
        updated_at=doc.get("updated_at"),
    )
