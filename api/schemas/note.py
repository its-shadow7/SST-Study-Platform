import re
from typing import Any, List, Literal, Optional, Union
from pydantic import BaseModel, Field, model_validator


def _parse_explicit_term_number(term: str) -> Optional[int]:
    """Parses explicit signed integer from term string if present."""
    if not term:
        return None
    match = re.search(r"(-?\d+)", str(term))
    return int(match.group(1)) if match else None


def extract_term_number(term: str) -> int:
    """Extracts positive integer term number from string like 'Term 5' or 'term-3'."""
    parsed = _parse_explicit_term_number(term)
    if parsed is None or parsed < 1:
        return 1
    return parsed


def _validate_term_consistency(term: str, term_number: Optional[int]) -> None:
    """Ensures term_number is >= 1 and matches any explicit term number inside `term`."""
    if term_number is None:
        raise ValueError("term_number is required and must be >= 1.")
    if term_number < 1:
        raise ValueError("term_number must be at least 1.")
    label_num = _parse_explicit_term_number(term)
    if label_num is not None and label_num != term_number:
        raise ValueError(
            f"term_number ({term_number}) does not match term label '{term}'."
        )


class NoteSection(BaseModel):
    section_id: str = Field(..., min_length=1, max_length=128, description="Unique slug for section within the note")
    heading: str = Field(..., min_length=1, max_length=300, description="Section title")
    body: str = Field(..., max_length=100_000, description="Markdown and LaTeX formatted body content")
    citations: List[str] = Field(default_factory=list, max_length=50, description="Academic citations and references")


class StudentQuizOption(BaseModel):
    id: str = Field(..., description="Option identifier e.g. 'opt-1', 'A'")
    text: str = Field(..., description="Option text")


class QuizOption(StudentQuizOption):
    is_correct: Optional[bool] = Field(None, description="Optional correctness flag from fixtures")


class _QuizQuestionBase(BaseModel):
    id: str = Field(..., description="Unique question identifier")
    type: Literal["single_choice", "multiple_choice"] = Field("single_choice", description="Question choice mode")
    question: str = Field(..., description="Question prompt text with LaTeX math support")
    difficulty: Literal["easy", "medium", "hard"] = Field("medium", description="Question difficulty tier")
    subtopic: Optional[str] = Field(None, description="Optional subtopic label")

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if "id" not in normalized and "question_id" in normalized:
            normalized["id"] = normalized.pop("question_id")
        if "correctOptionIds" not in normalized and "correct_answer" in normalized:
            normalized["correctOptionIds"] = normalized.pop("correct_answer")
        if "type" not in normalized and "multi_select" in normalized:
            normalized["type"] = "multiple_choice" if normalized.pop("multi_select") else "single_choice"
        return normalized


class StudentQuizQuestion(_QuizQuestionBase):
    options: List[StudentQuizOption] = Field(default_factory=list, description="List of student-visible options")


class QuizQuestion(_QuizQuestionBase):
    options: List[QuizOption] = Field(default_factory=list, description="List of options")
    correctOptionIds: List[str] = Field(default_factory=list, description="List of correct option IDs")
    explanation: str = Field("", description="Detailed explanation for the solution")


class _NoteQuizBase(BaseModel):
    title: str = Field("Topic Comprehension Quiz", description="Quiz title")
    description: str = Field("", description="Quiz overview description")
    estimated_minutes: int = Field(15, ge=1, description="Estimated completion time in minutes")
    quiz_id: Optional[str] = Field(None, description="Optional quiz identifier")
    time_limit: Optional[Union[int, str]] = Field(None, description="Optional time limit in minutes or label")


class StudentNoteQuiz(_NoteQuizBase):
    questions: List[StudentQuizQuestion] = Field(default_factory=list, description="Student-safe quiz questions")


class NoteQuiz(_NoteQuizBase):
    questions: List[QuizQuestion] = Field(default_factory=list, max_length=100, description="Quiz questions")


class HtmlPackageVersion(BaseModel):
    version: int = Field(..., ge=1)
    checksum: str = Field(...)
    storage_prefix: str = Field(...)
    entry_file: str = Field("index.html")
    bridge_protocol_version: int = Field(1, ge=1)
    status: Literal["published", "archived"] = Field("published")
    created_at: str = Field(...)
    created_by: str = Field("")


class HtmlPackageMetadata(BaseModel):
    current_version: int = Field(..., ge=1)
    storage_prefix: str = Field(...)
    entry_file: str = Field("index.html")
    content_checksum: str = Field(...)
    bridge_protocol_version: int = Field(1, ge=1)
    published_at: Optional[str] = Field(None)
    published_by: Optional[str] = Field(None)
    versions: List[HtmlPackageVersion] = Field(default_factory=list)


def _normalize_note_payload(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    normalized = dict(data)
    term = normalized.get("term", "")
    if "term_number" not in normalized or normalized.get("term_number") is None:
        normalized["term_number"] = extract_term_number(term)
    if not normalized.get("content_format"):
        normalized["content_format"] = "legacy_json"

    raw_quiz = normalized.get("quiz")
    if isinstance(raw_quiz, list):
        title_prefix = normalized.get("topic_title") or "Topic"
        normalized["quiz"] = {
            "title": f"{title_prefix} Quiz",
            "description": "Comprehension questions",
            "estimated_minutes": 15,
            "questions": raw_quiz,
        }
    return normalized


class _NoteBodyBase(BaseModel):
    schema_version: int = Field(1, description="Schema version number")
    note_id: str = Field(..., pattern=r"^[a-z0-9-]+$", description="Kebab-case unique note identifier")
    term: str = Field(..., description="Curriculum term label e.g. 'Term 5'")
    term_number: int = Field(..., ge=1, description="Integer term number e.g. 5")
    subject_code: str = Field(..., description="Course code e.g. 'CML', 'CN'")
    topic_title: str = Field(..., description="Full lecture title")
    tags: List[str] = Field(default_factory=list, description="Searchable tags")
    prerequisites: List[str] = Field(default_factory=list, max_length=20, description="Prerequisite note IDs or topics")
    learning_objectives: List[str] = Field(default_factory=list, description="Key learning objectives")
    summary: str = Field(..., description="Short introductory summary")
    key_takeaways: List[str] = Field(default_factory=list, description="Bullet takeaways")
    sections: List[NoteSection] = Field(default_factory=list, description="Lecture sections")
    last_updated: str = Field(..., description="ISO 8601 update timestamp")
    approval_status: Literal["draft", "approved"] = Field("approved", description="Publication status")
    content_format: Literal["legacy_json", "html_package"] = Field("legacy_json")
    html_package: Optional[HtmlPackageMetadata] = Field(default=None)

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data: Any) -> Any:
        return _normalize_note_payload(data)

    @model_validator(mode="after")
    def validate_term_bounds(self):
        _validate_term_consistency(self.term, self.term_number)
        return self


class StudentNoteResponse(_NoteBodyBase):
    quiz: Optional[StudentNoteQuiz] = Field(default=None, description="Student-safe comprehension quiz without answer keys")


class NoteDocument(_NoteBodyBase):
    quiz: Optional[NoteQuiz] = Field(default=None, description="Interactive comprehension quiz")


def serialize_note_for_user(doc: dict, user: dict) -> Union[NoteDocument, StudentNoteResponse]:
    """Returns full NoteDocument only for moderators/admins; strips quiz answers for students."""
    if user.get("role") in ("moderator", "admin"):
        return NoteDocument(**doc)
    return StudentNoteResponse(**doc)


class NoteIndexItem(BaseModel):
    schema_version: int = Field(1, description="Schema version number")
    note_id: str = Field(..., description="Unique note identifier")
    term: str = Field(..., description="Term label")
    term_number: int = Field(1, ge=1, description="Integer term number")
    subject_code: str = Field(..., description="Course code")
    topic_title: str = Field(..., description="Lecture title")
    tags: List[str] = Field(default_factory=list)
    learning_objectives: List[str] = Field(default_factory=list)
    summary: str = Field("")
    key_takeaways: List[str] = Field(default_factory=list)
    last_updated: str = Field(..., description="ISO 8601 update timestamp")
    approval_status: Literal["draft", "approved"] = Field("approved")
    content_format: Literal["legacy_json", "html_package"] = Field("legacy_json")
    html_package: Optional[HtmlPackageMetadata] = Field(default=None)

    @model_validator(mode="before")
    @classmethod
    def populate_term_number(cls, data: Any) -> Any:
        if isinstance(data, dict):
            normalized = dict(data)
            if "term_number" not in normalized or normalized.get("term_number") is None:
                normalized["term_number"] = extract_term_number(normalized.get("term", ""))
            if not normalized.get("content_format"):
                normalized["content_format"] = "legacy_json"
            return normalized
        return data

    @model_validator(mode="after")
    def validate_term_bounds(self):
        _validate_term_consistency(self.term, self.term_number)
        return self


class NoteUpsertRequest(BaseModel):
    schema_version: int = Field(1, description="Schema version")
    note_id: str = Field(..., pattern=r"^[a-z0-9-]+$", description="Kebab-case note ID")
    term: str = Field(..., description="Term label e.g. 'Term 5'")
    term_number: Optional[int] = Field(None, ge=1, le=32, description="Integer term number")
    subject_code: str = Field(..., description="Subject code e.g. 'CML'")
    topic_title: str = Field(..., description="Topic title")
    tags: List[str] = Field(default_factory=list, max_length=30)
    prerequisites: List[str] = Field(default_factory=list, max_length=20)
    learning_objectives: List[str] = Field(default_factory=list, max_length=50)
    summary: str = Field(..., max_length=10_000, description="Summary")
    key_takeaways: List[str] = Field(default_factory=list, max_length=50)
    sections: List[NoteSection] = Field(default_factory=list, max_length=100)
    quiz: Optional[NoteQuiz] = Field(default=None)
    approval_status: Literal["draft", "approved"] = Field("approved")
    last_updated: Optional[str] = Field(None, description="Optional ISO timestamp")

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data: Any) -> Any:
        return _normalize_note_payload(data)

    @model_validator(mode="after")
    def validate_term_bounds(self):
        _validate_term_consistency(self.term, self.term_number)
        return self
