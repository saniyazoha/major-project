import logging
from typing import List, Tuple, Optional
from sqlalchemy import func, case
from sqlalchemy.orm import Session
from app.models.lecture import Lecture
from app.models.batch import Batch
from app.models.subject import Subject
from app.models.enrollment import Enrollment
from app.models.doubt import Doubt
from app.models.concept_edge import ConceptEdge
from app.models.note_embedding import NoteEmbedding
from app.services import storage_service

logger = logging.getLogger(__name__)


def create_lecture(
    db: Session,
    title: str,
    batch_id: int,
    faculty_id: int,
    original_filename: str,
    file_type: str,
    file_size: int,
    storage_path: str,
) -> Tuple[Lecture | None, str | None]:
    """Create a new lecture record attached to a batch owned by the faculty."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if not batch:
        return None, "BATCH_NOT_FOUND"

    subject = db.query(Subject).filter(Subject.id == batch.subject_id).first()
    if not subject or subject.faculty_id != faculty_id:
        return None, "NOT_BATCH_OWNER"

    lecture = Lecture(
        title=title,
        subject_id=subject.id,
        batch_id=batch_id,
        faculty_id=faculty_id,
        original_filename=original_filename,
        file_type=file_type,
        file_size=file_size,
        storage_path=storage_path,
        status="uploaded",
    )
    db.add(lecture)
    db.commit()
    db.refresh(lecture)
    return lecture, None


def get_lectures_for_user(
    db: Session,
    user_id: int,
    role: str,
    batch_id: int | None = None,
    subject_id: int | None = None,
) -> List[Lecture]:
    """Retrieve lectures accessible to the user based on role, broadcast status, and optional subject/batch filters."""
    if role == "faculty":
        query = db.query(Lecture).filter(Lecture.faculty_id == user_id)
        if subject_id is not None:
            query = query.filter(Lecture.subject_id == subject_id)
        if batch_id is not None:
            query = query.filter(Lecture.batch_id == batch_id)
        lectures = query.order_by(Lecture.created_at.desc()).all()

        if lectures:
            lecture_ids = [l.id for l in lectures]
            doubt_counts = (
                db.query(
                    Doubt.lecture_id,
                    func.count(Doubt.id).label("total_doubts"),
                    func.coalesce(func.sum(case((Doubt.status == "pending", 1), else_=0)), 0).label("pending_doubts"),
                )
                .filter(Doubt.lecture_id.in_(lecture_ids))
                .group_by(Doubt.lecture_id)
                .all()
            )
            count_map = {
                row[0]: (row[1] or 0, row[2] or 0) for row in doubt_counts
            }
            for l in lectures:
                total, pending = count_map.get(l.id, (0, 0))
                l.doubt_count = total
                l.pending_doubt_count = pending

        return lectures
    elif role == "student":
        # Students must only see lectures where enrolled in the batch AND status is "broadcast"
        query = (
            db.query(Lecture)
            .join(Enrollment, Lecture.batch_id == Enrollment.batch_id)
            .filter(
                Enrollment.student_id == user_id,
                func.lower(Lecture.status) == "broadcast"
            )
        )
        if subject_id is not None:
            query = query.filter(Lecture.subject_id == subject_id)
        if batch_id is not None:
            query = query.filter(Lecture.batch_id == batch_id)
        return query.distinct().order_by(Lecture.created_at.desc()).all()
    return []


def get_lecture_by_id(
    db: Session, lecture_id: int, user_id: int, role: str
) -> Tuple[Lecture | None, str | None]:
    """Retrieve a single lecture by ID if the user has valid access rights."""
    lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
    if not lecture:
        return None, "LECTURE_NOT_FOUND"

    if role == "faculty":
        if lecture.faculty_id != user_id:
            return None, "ACCESS_DENIED"

        doubt_counts = (
            db.query(
                func.count(Doubt.id),
                func.coalesce(func.sum(case((Doubt.status == "pending", 1), else_=0)), 0),
            )
            .filter(Doubt.lecture_id == lecture_id)
            .first()
        )
        if doubt_counts:
            lecture.doubt_count = doubt_counts[0] or 0
            lecture.pending_doubt_count = doubt_counts[1] or 0
        else:
            lecture.doubt_count = 0
            lecture.pending_doubt_count = 0

        return lecture, None
    elif role == "student":
        # Enrolled student must be denied access if status is not "broadcast"
        if (lecture.status or "").lower() != "broadcast":
            return None, "ACCESS_DENIED"

        enrollment = (
            db.query(Enrollment)
            .filter(Enrollment.batch_id == lecture.batch_id, Enrollment.student_id == user_id)
            .first()
        )
        if not enrollment:
            return None, "ACCESS_DENIED"
        return lecture, None

    return None, "ACCESS_DENIED"


def delete_lecture(
    db: Session, lecture_id: int, faculty_id: int
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Delete a lecture and all its dependent resources with ownership verification,
    cascade cleanup of child database records, audio storage removal, and safe transaction ordering.

    Transaction sequence:
    1. Authenticate & verify faculty ownership.
    2. Explicitly clean unmapped lecture-specific records (ConceptEdge, NoteEmbedding).
    3. Delete the lecture entity (cascades mapped child records via ORM cascade).
    4. Commit database transaction. If commit fails, rollback and never attempt storage deletion.
    5. Only after successful DB commit, attempt Supabase Storage audio deletion.
    6. If storage deletion fails, log orphaned storage path server-side and return storage warning
       without misrepresenting DB deletion or rolling back already-committed state.

    Preserves SubjectGlossary records because they belong to the subject, not the lecture.

    Returns:
        (success, error, storage_warning)
        - Success with storage cleaned: (True, None, None)
        - DB deleted, storage cleanup failed/pending: (True, None, storage_warning)
        - Not found: (False, "LECTURE_NOT_FOUND", None)
        - Forbidden: (False, "ACCESS_DENIED", None)
        - Database error: (False, f"DATABASE_ERROR: {str(e)}", None)
    """
    lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
    if not lecture:
        return False, "LECTURE_NOT_FOUND", None

    if lecture.faculty_id != faculty_id:
        return False, "ACCESS_DENIED", None

    storage_path = lecture.storage_path

    try:
        # 1. Explicitly clean unmapped lecture-specific records
        db.query(ConceptEdge).filter(ConceptEdge.lecture_id == lecture_id).delete(synchronize_session="fetch")
        db.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture_id).delete(synchronize_session="fetch")

        # 2. Delete the lecture entity (cascades mapped child records via ORM cascade)
        db.delete(lecture)

        # 3. Commit database transaction first
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"Database deletion failed for lecture {lecture_id}: {e}")
        return False, f"DATABASE_ERROR: {str(e)}", None

    # 4. Only after successful DB commit, attempt Supabase Storage audio deletion
    storage_warning = None
    if storage_path and storage_path.strip():
        try:
            storage_service.delete_lecture_file(storage_path)
        except storage_service.StorageError as se:
            storage_warning = f"Storage cleanup failed: {str(se)}"
            logger.warning(
                f"Lecture {lecture_id} database records committed deletion, but storage cleanup failed "
                f"for orphaned path '{storage_path}'. Error: {se}"
            )
        except Exception as se:
            storage_warning = f"Storage cleanup failed: {str(se)}"
            logger.warning(
                f"Lecture {lecture_id} database records committed deletion, but unexpected storage cleanup error "
                f"occurred for orphaned path '{storage_path}'. Error: {se}"
            )

    return True, None, storage_warning
