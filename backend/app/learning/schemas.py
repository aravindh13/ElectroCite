"""The learning API contract. frontend/src/learning/types.ts mirrors this file."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints, model_validator


def text(limit: int, minimum: int = 1):
    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=minimum, max_length=limit)
    ]


Topic = text(200, 2)
Name = text(200)
Difficulty = Literal["easy", "medium", "hard"]
Rating = Literal["again", "hard", "good", "easy"]
QuizKind = Literal["mcq", "true_false", "numerical"]
PracticeKind = Literal["short", "mcq", "true_false", "numerical"]
Category = Literal[
    "definition", "formula", "variable", "law", "component", "semiconductor", "comparison",
    "concept",
]
Count = Annotated[int, Field(ge=1, le=10)]


class Ref(BaseModel):
    document: str
    chapter: str
    section: str
    page: int  # original PDF page
    page_end: int


class Selection(BaseModel):
    topic: Topic | None = None
    document: Name | None = None
    chapter: Name | None = None


class CardGenerate(Selection):
    count: Count = 5
    difficulty: Difficulty = "medium"

    @model_validator(mode="after")
    def something_to_write_about(self):
        if not (self.topic or self.chapter or self.document):
            raise ValueError("give a topic, a textbook or a chapter")
        return self


class CardCreate(BaseModel):
    front: text(300)
    back: text(600)
    category: Category = "concept"
    difficulty: Difficulty = "medium"
    document: Name | None = None
    page: Annotated[int, Field(ge=1)] | None = None


class CardPatch(BaseModel):
    front: text(300) | None = None
    back: text(600) | None = None
    difficulty: Difficulty | None = None


class Card(BaseModel):
    id: int
    front: str
    back: str
    category: str
    difficulty: str
    origin: Literal["generated", "edited", "manual"]
    ref: Ref | None
    created_at: str
    due: str
    new: bool
    mastered: bool


class CardBatch(BaseModel):
    cards: list[Card]
    rejected: int
    duplicates: int


class ReviewIn(BaseModel):
    card_id: int
    rating: Rating
    key: text(64, 8)  # one per button press, so a resent request is not a second review


class Review(BaseModel):
    id: int
    card_id: int
    rating: Rating
    reviewed_at: str
    due: str


class QuizGenerate(Selection):
    difficulty: Difficulty = "medium"
    count: Count = 5
    kinds: Annotated[list[QuizKind], Field(min_length=1, max_length=3)] = [
        "mcq", "true_false", "numerical",
    ]
    time_limit_s: Annotated[int, Field(ge=30, le=7200)] | None = None

    @model_validator(mode="after")
    def something_to_write_about(self):
        if not (self.topic or self.chapter or self.document):
            raise ValueError("give a topic, a textbook or a chapter")
        return self


class PublicQuestion(BaseModel):
    """What a student sees before submitting: no answer, no explanation, no section hint."""

    id: int
    kind: PracticeKind
    text: str
    options: list[str] | None
    difficulty: str
    origin: Literal["generated"]


class Quiz(BaseModel):
    id: int
    topic: str
    difficulty: str
    time_limit_s: int | None
    created_at: str
    submitted: bool
    questions: list[PublicQuestion]
    rejected: int = 0


class QuizSummary(BaseModel):
    id: int
    topic: str
    difficulty: str
    question_count: int
    created_at: str
    score: int | None
    total: int | None


class Submission(BaseModel):
    answers: Annotated[
        dict[int, StrictBool | StrictInt | text(60)], Field(max_length=20)
    ]


class ResultQuestion(PublicQuestion):
    your_answer: str | None
    correct: bool
    correct_answer: str
    explanation: str
    ref: Ref


class QuizResult(BaseModel):
    quiz_id: int
    score: int
    total: int
    late: bool
    submitted_at: str
    questions: list[ResultQuestion]


class PracticeGenerate(Selection):
    question: text(1000, 3) | None = None  # generate questions similar to this one
    difficulty: Difficulty = "medium"
    count: Count = 4
    kinds: Annotated[list[PracticeKind], Field(min_length=1, max_length=4)] = [
        "short", "numerical",
    ]
    from_mistakes: bool = False

    @model_validator(mode="after")
    def something_to_write_about(self):
        if not (self.from_mistakes or self.topic or self.question or self.chapter):
            raise ValueError("give a topic or a question, or practise from your mistakes")
        return self


class PracticeQuestion(PublicQuestion):
    answer: str
    explanation: str
    ref: Ref


class PracticeBatch(BaseModel):
    questions: list[PracticeQuestion]
    rejected: int
    duplicates: int
    focus: str | None = None  # the section chosen from the learner's mistakes


class Topics(BaseModel):
    sections: list[dict]
    chapters: list[dict]


class Learner(BaseModel):
    token: str
