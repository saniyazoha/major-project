from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class LectureAnalyticsResponse(BaseModel):
    id: int
    lecture_id: int
    avg_wpm: float
    wpm_by_segment_json: str
    word_frequency_json: str
    filler_word_counts_json: str
    keyword_frequency_json: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FacultyDashboardMetricsResponse(BaseModel):
    average_quiz_score: Optional[float] = None
    total_quiz_attempts: int = 0
    average_speaking_rate: Optional[float] = None
    lectures_with_speaking_rate: int = 0
    total_lectures: int = 0
    broadcast_lectures: int = 0

    model_config = ConfigDict(from_attributes=True)
