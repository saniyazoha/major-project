from typing import Optional
from pydantic import BaseModel, ConfigDict
from datetime import datetime


class NoteResponse(BaseModel):
    id: int
    lecture_id: int
    markdown_content: str
    summary_text: str = ""
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FlashcardResponse(BaseModel):
    id: int
    lecture_id: int
    question: str
    answer: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QuizResponse(BaseModel):
    id: int
    lecture_id: int
    question: str
    options_json: str
    correct_answer: str
    explanation: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GlossaryResponse(BaseModel):
    id: int
    lecture_id: int
    term: str
    definition: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AskAIRequest(BaseModel):
    question: str


class AskAIResponse(BaseModel):
    answer: str
    remaining_questions: Optional[int] = None
    daily_limit: Optional[int] = None


class AskAIQuotaResponse(BaseModel):
    remaining_questions: int
    daily_limit: int
    used_today: int
    resets_at: str = "00:00 UTC"
