import logging
from datetime import datetime, timezone
from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.core.dependencies import get_current_student, require_note_access
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.note import NoteQuiz, QuizQuestion, _normalize_note_payload
from api.schemas.quiz import (
    QuizAttemptResponse,
    SaveQuizAttemptRequest,
    UserQuizStats,
)

logger = logging.getLogger("api.routes.quizzes")

router = APIRouter(tags=["quizzes"])


def _extract_note_questions(note: dict) -> List[QuizQuestion]:
    normalized = _normalize_note_payload(note)
    raw_quiz = normalized.get("quiz")
    if not raw_quiz:
        return []
    return NoteQuiz.model_validate(raw_quiz).questions


def _grade_quiz_attempt(note: dict, payload: SaveQuizAttemptRequest) -> dict:
    """
    Validates submitted question/option IDs against the note's quiz definition and
    recomputes score, total_questions, percentage, and completion status server-side.
    """
    questions = _extract_note_questions(note)
    question_map: Dict[str, QuizQuestion] = {q.id: q for q in questions}

    if not question_map and (
        payload.selected_answers or payload.checked_questions or payload.is_completed
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This lecture note does not contain a quiz.",
        )

    for q_id in payload.selected_answers:
        if q_id not in question_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown quiz question ID '{q_id}'.",
            )

    for q_id in payload.checked_questions:
        if q_id not in question_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown checked question ID '{q_id}'.",
            )

    clean_answers: Dict[str, List[str]] = {}
    for q_id, chosen_ids in payload.selected_answers.items():
        q = question_map[q_id]
        valid_option_ids = {opt.id for opt in q.options}
        for opt_id in chosen_ids:
            if opt_id not in valid_option_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid option ID '{opt_id}' for question '{q_id}'.",
                )
        deduped = list(dict.fromkeys(chosen_ids))
        if q.type == "single_choice" and len(deduped) > 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Single-choice question '{q_id}' accepts at most one option.",
            )
        if deduped:
            clean_answers[q_id] = deduped

    clean_checked: Dict[str, bool] = {
        q_id: True for q_id, is_chk in payload.checked_questions.items() if is_chk
    }

    score = 0
    for q in questions:
        if not clean_checked.get(q.id):
            continue
        expected_ids = set(q.correctOptionIds or [opt.id for opt in q.options if opt.is_correct])
        if expected_ids and set(clean_answers.get(q.id, [])) == expected_ids:
            score += 1

    total_questions = len(questions)
    percentage = round((score / total_questions) * 100) if total_questions > 0 else 0
    all_checked = total_questions > 0 and all(
        clean_checked.get(q.id) and len(clean_answers.get(q.id, [])) > 0
        for q in questions
    )
    is_completed = bool(payload.is_completed and all_checked)

    return {
        "selected_answers": clean_answers,
        "checked_questions": clean_checked,
        "is_completed": is_completed,
        "score": score,
        "total_questions": total_questions,
        "percentage": percentage,
    }


@router.get("/api/notes/{note_id}/quiz/attempt", response_model=QuizAttemptResponse)
async def get_quiz_attempt(
    note_id: str,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Fetch student's saved quiz progress / answers for a specific lecture note."""
    note = require_note_access(note_id, user, repos)
    clean_note_id = note["note_id"]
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
    note = require_note_access(note_id, user, repos)
    clean_note_id = note["note_id"]
    user_id = user["user_id"]
    graded = _grade_quiz_attempt(note, payload)
    update_data = {
        "user_id": user_id,
        "note_id": clean_note_id,
        **graded,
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
    note = require_note_access(note_id, user, repos)
    repos.quizzes.delete_attempt(user["user_id"], note["note_id"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/users/me/quiz-stats", response_model=UserQuizStats)
async def get_my_quiz_stats(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Returns the authenticated student's aggregated quiz performance statistics."""
    return UserQuizStats(**repos.quizzes.get_user_stats(user["user_id"]))
