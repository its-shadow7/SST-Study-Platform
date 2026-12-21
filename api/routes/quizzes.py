import logging
from datetime import datetime, timezone
from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from api.core.config import settings
from api.core.dependencies import get_current_student, require_note_access
from api.core.rate_limiter import enforce_rate_limit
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


def _expected_option_ids(question: QuizQuestion) -> List[str]:
    return list(question.correctOptionIds or [opt.id for opt in question.options if opt.is_correct])


def _build_question_feedback(
    questions: List[QuizQuestion],
    selected_answers: Dict[str, List[str]],
    checked_questions: Dict[str, bool],
) -> Dict[str, dict]:
    """Returns grading feedback strictly for questions the student has already checked."""
    feedback: Dict[str, dict] = {}
    for q in questions:
        if not checked_questions.get(q.id):
            continue
        chosen = selected_answers.get(q.id, [])
        if not chosen:
            continue
        expected_ids = _expected_option_ids(q)
        is_correct = bool(expected_ids) and (set(chosen) == set(expected_ids))
        feedback[q.id] = {
            "is_correct": is_correct,
            "correct_option_ids": expected_ids,
            "explanation": q.explanation or "",
        }
    return feedback


def _grade_quiz_attempt(note: dict, payload: SaveQuizAttemptRequest) -> dict:
    """
    Validates submitted question/option IDs against the note's quiz definition and
    recomputes score, total_questions, percentage, completion status, and checked
    question feedback server-side.
    """
    questions = _extract_note_questions(note)
    question_map: Dict[str, QuizQuestion] = {q.id: q for q in questions}

    if not question_map and (
        payload.selected_answers or payload.checked_questions or payload.is_completed
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="This lecture note does not contain a quiz.",
        )

    for q_id in payload.selected_answers:
        if q_id not in question_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown quiz question ID '{q_id}'.",
            )

    for q_id in payload.checked_questions:
        if q_id not in question_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown checked question ID '{q_id}'.",
            )

    clean_answers: Dict[str, List[str]] = {}
    for q_id, chosen_ids in payload.selected_answers.items():
        q = question_map[q_id]
        valid_option_ids = {opt.id for opt in q.options}
        for opt_id in chosen_ids:
            if opt_id not in valid_option_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Invalid option ID '{opt_id}' for question '{q_id}'.",
                )
        deduped = list(dict.fromkeys(chosen_ids))
        if q.type == "single_choice" and len(deduped) > 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Single-choice question '{q_id}' accepts at most one option.",
            )
        if deduped:
            clean_answers[q_id] = deduped

    clean_checked: Dict[str, bool] = {}
    for q_id, is_chk in payload.checked_questions.items():
        if not is_chk:
            continue
        if not clean_answers.get(q_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Cannot check question '{q_id}' without selecting an answer.",
            )
        clean_checked[q_id] = True

    question_feedback = _build_question_feedback(questions, clean_answers, clean_checked)
    score = sum(1 for item in question_feedback.values() if item["is_correct"])

    total_questions = len(questions)
    questions_attempted = len(clean_checked)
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
        "questions_available": total_questions,
        "questions_attempted": questions_attempted,
        "percentage": percentage,
        "question_feedback": question_feedback,
    }


@router.get("/api/notes/{note_id}/quiz/attempt", response_model=QuizAttemptResponse)
def get_quiz_attempt(
    note_id: str,
    request: Request,
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): fetches user + quiz doc concurrently, then saved progress."""
    from api.core.dependencies import authenticate_and_require_note_access
    from api.core.timing import measure_sequential_db

    user, note = authenticate_and_require_note_access(request, note_id, repos, quiz_only=True)
    clean_note_id = note["note_id"]
    user_id = user["user_id"]
    with measure_sequential_db("db_note"):
        doc = repos.quizzes.get_attempt(user_id, clean_note_id)
    if doc:
        selected = doc.get("selected_answers", {})
        checked = doc.get("checked_questions", {})
        feedback = _build_question_feedback(_extract_note_questions(note), selected, checked)
        total_q = doc.get("total_questions", 0)
        return QuizAttemptResponse(
            note_id=clean_note_id,
            user_id=user_id,
            selected_answers=selected,
            checked_questions=checked,
            is_completed=doc.get("is_completed", False),
            score=doc.get("score", 0),
            total_questions=total_q,
            questions_available=doc.get("questions_available", total_q),
            questions_attempted=doc.get("questions_attempted", len(checked)),
            percentage=doc.get("percentage", 0),
            revision=int(doc.get("revision", 1)),
            updated_at=doc.get("updated_at"),
            question_feedback=feedback,
        )

    return QuizAttemptResponse(
        note_id=clean_note_id,
        user_id=user_id,
        selected_answers={},
        checked_questions={},
        is_completed=False,
        score=0,
        total_questions=0,
        questions_available=0,
        questions_attempted=0,
        percentage=0,
        revision=0,
        updated_at=None,
        question_feedback={},
    )


def _save_quiz_attempt_sync(
    note_id: str,
    payload: SaveQuizAttemptRequest,
    user: dict,
    repos: RepositoryBundle,
) -> QuizAttemptResponse:
    """Synchronous quiz grading and DB write executed in threadpool."""
    note = require_note_access(note_id, user, repos, quiz_only=True)
    clean_note_id = note["note_id"]
    user_id = user["user_id"]
    graded = _grade_quiz_attempt(note, payload)
    question_feedback = graded.pop("question_feedback", {})
    update_data = {
        "user_id": user_id,
        "note_id": clean_note_id,
        **graded,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        saved = repos.quizzes.save_attempt(
            user_id,
            clean_note_id,
            update_data,
            expected_revision=payload.expected_revision,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return QuizAttemptResponse(
        **update_data,
        revision=int(saved.get("revision", 1)),
        question_feedback=question_feedback,
    )


def _reset_quiz_attempt_sync(
    note_id: str,
    user: dict,
    repos: RepositoryBundle,
) -> None:
    """Synchronous quiz attempt reset executed in threadpool."""
    note = require_note_access(note_id, user, repos, metadata_only=True)
    repos.quizzes.delete_attempt(user["user_id"], note["note_id"])


@router.put("/api/notes/{note_id}/quiz/attempt", response_model=QuizAttemptResponse)
async def save_quiz_attempt(
    note_id: str,
    payload: SaveQuizAttemptRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF & DB save via threadpool and enforces rate limit."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    max_requests = getattr(settings, "RATE_LIMIT_QUIZ_SAVE_MAX", 60)
    window_seconds = getattr(settings, "RATE_LIMIT_QUIZ_SAVE_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:quiz_attempt_save:{user['user_id']}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} quiz saves per minute allowed.",
    )
    return await run_in_threadpool(_save_quiz_attempt_sync, note_id, payload, user, repos)


@router.delete("/api/notes/{note_id}/quiz/attempt", status_code=204)
async def reset_quiz_attempt(
    note_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF & DB reset via threadpool and enforces rate limit."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    max_requests = getattr(settings, "RATE_LIMIT_QUIZ_RESET_MAX", 15)
    window_seconds = getattr(settings, "RATE_LIMIT_QUIZ_RESET_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:quiz_attempt_reset:{user['user_id']}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} quiz resets per minute allowed.",
    )
    await run_in_threadpool(_reset_quiz_attempt_sync, note_id, user, repos)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/users/me/quiz-stats", response_model=UserQuizStats)
def get_my_quiz_stats(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): returns student's aggregated quiz stats."""
    return UserQuizStats(**repos.quizzes.get_user_stats(user["user_id"]))
