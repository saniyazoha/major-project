from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from typing import List

from app.db.session import get_db
from app.api.dependencies import require_faculty
from app.schemas.quiz_attempt import FacultyStudentProgressItem
from app.schemas.analytics import FacultyDashboardMetricsResponse
from app.schemas.doubt import DoubtResponse
from app.services import progress_service, analytics_service, doubt_service

router = APIRouter(prefix="/faculty", tags=["faculty"])


@router.get(
    "/student-progress",
    response_model=List[FacultyStudentProgressItem],
    status_code=status.HTTP_200_OK,
)
def get_faculty_student_progress(
    db: Session = Depends(get_db),
    current_faculty: dict = Depends(require_faculty),
):
    """Retrieve quiz progress for students enrolled in subjects owned by the faculty."""
    faculty_id = current_faculty["user_id"]
    return progress_service.get_faculty_student_progress(db, faculty_id=faculty_id)


@router.get(
    "/dashboard-metrics",
    response_model=FacultyDashboardMetricsResponse,
    status_code=status.HTTP_200_OK,
)
def get_faculty_dashboard_metrics(
    db: Session = Depends(get_db),
    current_faculty: dict = Depends(require_faculty),
):
    """Retrieve aggregate dashboard metrics for the authenticated faculty member."""
    faculty_id = current_faculty["user_id"]
    return analytics_service.get_faculty_dashboard_metrics(db, faculty_id=faculty_id)


@router.get(
    "/doubts",
    response_model=List[DoubtResponse],
    status_code=status.HTTP_200_OK,
)
def get_faculty_doubts(
    db: Session = Depends(get_db),
    current_faculty: dict = Depends(require_faculty),
):
    """Retrieve all student doubts for lectures owned by the authenticated faculty member."""
    faculty_id = current_faculty["user_id"]
    return doubt_service.get_doubts_for_faculty(db, faculty_id=faculty_id)
