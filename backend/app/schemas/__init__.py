from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.academic import (
    SubjectCreate,
    SubjectResponse,
    BatchCreate,
    BatchResponse,
    EnrollmentCreate,
    EnrollmentResponse,
    StudentResponse,
)
from app.schemas.lecture import LectureResponse
from app.schemas.transcript import TranscriptResponse, TranscriptUpdate
from app.schemas.generation import (
    NoteResponse,
    FlashcardResponse,
    QuizResponse,
    GlossaryResponse,
)
from app.schemas.analytics import LectureAnalyticsResponse, FacultyDashboardMetricsResponse
from app.schemas.quiz_attempt import (
    QuizAttemptCreate,
    QuizAttemptResponse,
    StudentQuizResult,
    FacultyQuizPerformanceResponse,
    MostMissedQuestion,
    StudentQuizStatsResponse,
    FacultyStudentProgressItem,
)
from app.schemas.flashcard_progress import (
    FlashcardProgressResponse,
    FlashcardReviewRequest,
    FlashcardReviewItemResponse,
)

__all__ = [
    "LoginRequest",
    "TokenResponse",
    "SubjectCreate",
    "SubjectResponse",
    "BatchCreate",
    "BatchResponse",
    "EnrollmentCreate",
    "EnrollmentResponse",
    "StudentResponse",
    "LectureResponse",
    "TranscriptResponse",
    "TranscriptUpdate",
    "NoteResponse",
    "FlashcardResponse",
    "QuizResponse",
    "GlossaryResponse",
    "LectureAnalyticsResponse",
    "FacultyDashboardMetricsResponse",
    "QuizAttemptCreate",
    "QuizAttemptResponse",
    "StudentQuizResult",
    "FacultyQuizPerformanceResponse",
    "MostMissedQuestion",
    "StudentQuizStatsResponse",
    "FacultyStudentProgressItem",
    "FlashcardProgressResponse",
    "FlashcardReviewRequest",
    "FlashcardReviewItemResponse",
]
