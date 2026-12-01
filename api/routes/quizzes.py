import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request, Response, status

from api.core.dependencies import get_current_student
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.quiz import (
    QuizAttemptResponse,
    SaveQuizAttemptRequest,
    UserQuizStats,
)

logger = logging.getLogger("api.routes.quizzes")

router = APIRouter(tags=["quizzes"])


@router.get("/api/notes/{note_id}/quiz/attempt", response_model=QuizAttemptResponse)
async def get_quiz_attempt(
    note_id: str,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Fetch student's saved quiz progress / answers for a specific lecture note."""
    clean_note_id = note_id.lower().strip()
    user_id = user["user_id"]
    doc = repos.quizzes.get_attempt(user_id, clean_note_id)
    if doc:
        return QuizAttemptResponse(
            note_id=clean_note_id,
            user_id=user_id,
            selected_answers=doc.get("selected_answers", {}),
            checked_questions=doc.get("checked_questions", {}),
            is_completed=doc.get("is_completed", False),
            score=doc.get("score", 0),
            total_questions=doc.get("total_questions", 0),
            percentage=doc.get("percentage", 0),
            updated_at=doc.get("updated_at"),
        )

    return QuizAttemptResponse(
        note_id=clean_note_id,
        user_id=user_id,
        selected_answers={},
        checked_questions={},
        is_completed=False,
        score=0,
        total_questions=0,
        percentage=0,
        updated_at=None,
    )


@router.put("/api/notes/{note_id}/quiz/attempt", response_model=QuizAttemptResponse)
async def save_quiz_attempt(
    note_id: str,
    payload: SaveQuizAttemptRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    clean_note_id = note_id.lower().strip()
    user_id = user["user_id"]
    update_data = {
        "user_id": user_id,
        "note_id": clean_note_id,
        "selected_answers": payload.selected_answers,
        "checked_questions": payload.checked_questions,
        "is_completed": payload.is_completed,
        "score": payload.score,
        "total_questions": payload.total_questions,
        "percentage": payload.percentage,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    repos.quizzes.save_attempt(user_id, clean_note_id, update_data)
    return QuizAttemptResponse(**update_data)


@router.delete("/api/notes/{note_id}/quiz/attempt", status_code=204)
async def reset_quiz_attempt(
    note_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    repos.quizzes.delete_attempt(user["user_id"], note_id.lower().strip())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/users/me/quiz-stats", response_model=UserQuizStats)
async def get_my_quiz_stats(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Returns the authenticated student's aggregated quiz performance statistics."""
    return UserQuizStats(**repos.quizzes.get_user_stats(user["user_id"]))
