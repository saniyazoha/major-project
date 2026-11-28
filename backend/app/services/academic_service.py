from sqlalchemy import func, distinct
from sqlalchemy.orm import Session
from typing import List, Tuple
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.enrollment import Enrollment
from app.models.student import Student
from app.models.lecture import Lecture


def create_subject(db: Session, name: str, faculty_id: int) -> Subject:
    """Create a new subject owned by the authenticated faculty."""
    subject = Subject(name=name, faculty_id=faculty_id)
    db.add(subject)
    db.commit()
    db.refresh(subject)
    subject.lecture_count = 0
    return subject


def get_subjects_for_user(db: Session, user_id: int, role: str) -> List[Subject]:
    """Retrieve subjects accessible to the user based on role, with accurate lecture counts."""
    if role == "faculty":
        subjects = db.query(Subject).filter(Subject.faculty_id == user_id).all()
        if subjects:
            subject_ids = [s.id for s in subjects]
            lecture_counts = (
                db.query(
                    Lecture.subject_id,
                    func.count(Lecture.id).label("total_lectures"),
                )
                .filter(
                    Lecture.faculty_id == user_id,
                    Lecture.subject_id.in_(subject_ids),
                )
                .group_by(Lecture.subject_id)
                .all()
            )
            count_map = {row[0]: row[1] for row in lecture_counts}
            for s in subjects:
                s.lecture_count = count_map.get(s.id, 0)
        return subjects
    elif role == "student":
        subjects = (
            db.query(Subject)
            .join(Batch, Subject.id == Batch.subject_id)
            .join(Enrollment, Batch.id == Enrollment.batch_id)
            .filter(Enrollment.student_id == user_id)
            .distinct()
            .all()
        )
        if subjects:
            subject_ids = [s.id for s in subjects]
            lecture_counts = (
                db.query(
                    Lecture.subject_id,
                    func.count(distinct(Lecture.id)).label("total_lectures"),
                )
                .join(Enrollment, Lecture.batch_id == Enrollment.batch_id)
                .filter(
                    Enrollment.student_id == user_id,
                    Lecture.subject_id.in_(subject_ids),
                    func.lower(Lecture.status) == "broadcast",
                )
                .group_by(Lecture.subject_id)
                .all()
            )
            count_map = {row[0]: row[1] for row in lecture_counts}
            for s in subjects:
                s.lecture_count = count_map.get(s.id, 0)
        return subjects
    return []


def create_batch_for_subject(
    db: Session, subject_id: int, batchname: str, faculty_id: int
) -> Tuple[Batch | None, str | None]:
    """Create a new batch under a subject if owned by the faculty."""
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        return None, "SUBJECT_NOT_FOUND"
    if subject.faculty_id != faculty_id:
        return None, "NOT_SUBJECT_OWNER"

    batch = Batch(subject_id=subject_id, batchname=batchname)
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return batch, None


def get_batches_for_subject(
    db: Session, subject_id: int, user_id: int, role: str
) -> Tuple[List[Batch] | None, str | None]:
    """Retrieve batches for a subject based on user role and access rights."""
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        return None, "SUBJECT_NOT_FOUND"

    if role == "faculty":
        if subject.faculty_id != user_id:
            return None, "NOT_SUBJECT_OWNER"
        batches = db.query(Batch).filter(Batch.subject_id == subject_id).all()
        return batches, None
    elif role == "student":
        batches = (
            db.query(Batch)
            .join(Enrollment, Batch.id == Enrollment.batch_id)
            .filter(Batch.subject_id == subject_id, Enrollment.student_id == user_id)
            .all()
        )
        return batches, None

    return [], None


def enroll_student_in_batch(
    db: Session, batch_id: int, student_id: int, faculty_id: int
) -> Tuple[Enrollment | None, str | None]:
    """Enroll a student into a batch belonging to a subject owned by the faculty."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if not batch:
        return None, "BATCH_NOT_FOUND"

    subject = db.query(Subject).filter(Subject.id == batch.subject_id).first()
    if not subject or subject.faculty_id != faculty_id:
        return None, "NOT_BATCH_OWNER"

    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        return None, "STUDENT_NOT_FOUND"

    existing = (
        db.query(Enrollment)
        .filter(Enrollment.batch_id == batch_id, Enrollment.student_id == student_id)
        .first()
    )
    if existing:
        return None, "ALREADY_ENROLLED"

    enrollment = Enrollment(student_id=student_id, batch_id=batch_id)
    db.add(enrollment)
    db.commit()
    db.refresh(enrollment)
    return enrollment, None


def get_students_in_batch(
    db: Session, batch_id: int, faculty_id: int
) -> Tuple[List[Student] | None, str | None]:
    """Retrieve enrolled students for a batch belonging to a subject owned by the faculty."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if not batch:
        return None, "BATCH_NOT_FOUND"

    subject = db.query(Subject).filter(Subject.id == batch.subject_id).first()
    if not subject or subject.faculty_id != faculty_id:
        return None, "NOT_BATCH_OWNER"

    students = (
        db.query(Student)
        .join(Enrollment, Student.id == Enrollment.student_id)
        .filter(Enrollment.batch_id == batch_id)
        .all()
    )
    return students, None


def get_student_by_rollno(db: Session, rollno: str) -> Student | None:
    """Look up an existing student by roll number / USN."""
    return db.query(Student).filter(Student.rollno == rollno).first()
