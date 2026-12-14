from typing import Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class SaveQuizAttemptRequest(BaseModel):
    selected_answers: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Map of question_id to list of chosen option IDs (e.g. {'q1': ['A']})"
    )
    checked_questions: Dict[str, bool] = Field(
        default_factory=dict,
        description="Map of question_id to whether the question answer was checked"
    )
    is_completed: bool = Field(
        False,
        description="Whether the entire quiz has been submitted/completed"
    )
    expected_revision: Optional[int] = Field(
        default=None,
        ge=0,
        description="Optional optimistic concurrency revision check"
    )

    @field_validator("selected_answers", "checked_questions")
    @classmethod
    def check_dict_size(cls, value):
        if len(value) > 200:
            raise ValueError("Quiz attempt payload cannot exceed 200 question entries.")
        return value


class QuestionFeedback(BaseModel):
    is_correct: bool = False
    correct_option_ids: List[str] = Field(default_factory=list)
    explanation: str = ""


class QuizAttemptResponse(BaseModel):
    note_id: str
    user_id: str
    selected_answers: Dict[str, List[str]] = Field(default_factory=dict)
    checked_questions: Dict[str, bool] = Field(default_factory=dict)
    is_completed: bool = False
    score: int = 0
    total_questions: int = 0
    questions_available: int = 0
    questions_attempted: int = 0
    percentage: int = 0
    revision: int = Field(default=0, ge=0)
    updated_at: Optional[str] = None
    question_feedback: Dict[str, QuestionFeedback] = Field(default_factory=dict)


class UserQuizStats(BaseModel):
    quizzes_attempted: int = 0
    quizzes_completed: int = 0
    total_questions_answered: int = 0
    questions_available: int = 0
    questions_attempted: int = 0
    questions_correct: int = 0
    total_correct: int = 0
    accuracy: int = 0
