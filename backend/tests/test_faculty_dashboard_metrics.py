import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db.base import Base
from app.db.session import get_db
from app.models.faculty import Faculty
from app.models.student import Student
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.lecture import Lecture
from app.models.quiz import Quiz
from app.models.quiz_attempt import QuizAttempt
from app.models.lecture_analytics import LectureAnalytics
from app.core import security
from app.services import analytics_service


@pytest.fixture
def metrics_test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Faculty 1 (Prof Alpha), Faculty 2 (Prof Beta), Faculty 3 (Empty Prof Gamma)
    fac1 = Faculty(name="Prof Alpha", username="alpha", password_hash=security.hash_password("Pass123!"))
    fac2 = Faculty(name="Prof Beta", username="beta", password_hash=security.hash_password("Pass123!"))
    fac3 = Faculty(name="Prof Gamma", username="gamma", password_hash=security.hash_password("Pass123!"))
    session.add_all([fac1, fac2, fac3])
    session.commit()

    # Student
    stu1 = Student(name="Student Alice", rollno="STU001", username="alice", password_hash=security.hash_password("Pass123!"))
    stu2 = Student(name="Student Bob", rollno="STU002", username="bob", password_hash=security.hash_password("Pass123!"))
    session.add_all([stu1, stu2])
    session.commit()

    # Subjects & Batches
    sub1 = Subject(name="Distributed Systems", faculty_id=fac1.id)
    sub2 = Subject(name="Machine Learning", faculty_id=fac2.id)
    session.add_all([sub1, sub2])
    session.commit()

    batch1 = Batch(batchname="DS-2026", subject_id=sub1.id)
    batch2 = Batch(batchname="ML-2026", subject_id=sub2.id)
    session.add_all([batch1, batch2])
    session.commit()

    # Tokens
    fac1_token = security.create_access_token({"sub": str(fac1.id), "role": "faculty", "username": fac1.username})
    fac2_token = security.create_access_token({"sub": str(fac2.id), "role": "faculty", "username": fac2.username})
    fac3_token = security.create_access_token({"sub": str(fac3.id), "role": "faculty", "username": fac3.username})
    stu1_token = security.create_access_token({"sub": str(stu1.id), "role": "student", "username": stu1.username})

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield {
        "client": client,
        "session": session,
        "fac1": fac1,
        "fac2": fac2,
        "fac3": fac3,
        "stu1": stu1,
        "stu2": stu2,
        "sub1": sub1,
        "sub2": sub2,
        "batch1": batch1,
        "batch2": batch2,
        "fac1_token": fac1_token,
        "fac2_token": fac2_token,
        "fac3_token": fac3_token,
        "stu1_token": stu1_token,
    }

    app.dependency_overrides.clear()
    session.close()


def test_empty_faculty_returns_null_metrics(metrics_test_db):
    """Faculty with no lectures returns null for quiz score and WPM, 0 counts."""
    client = metrics_test_db["client"]
    token = metrics_test_db["fac3_token"]

    response = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_lectures"] == 0
    assert data["broadcast_lectures"] == 0
    assert data["average_quiz_score"] is None
    assert data["total_quiz_attempts"] == 0
    assert data["average_speaking_rate"] is None
    assert data["lectures_with_speaking_rate"] == 0


def test_lectures_without_analytics_or_quizzes(metrics_test_db):
    """Faculty with lectures but no analytics or quizzes returns None for metrics."""
    client = metrics_test_db["client"]
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]
    sub1 = metrics_test_db["sub1"]
    batch1 = metrics_test_db["batch1"]
    token = metrics_test_db["fac1_token"]

    lec1 = Lecture(
        title="Lec 1",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec1.mp4",
        status="broadcast",
    )
    lec2 = Lecture(
        title="Lec 2",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec2.mp4",
        status="uploaded",
    )
    session.add_all([lec1, lec2])
    session.commit()

    response = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_lectures"] == 2
    assert data["broadcast_lectures"] == 1
    assert data["average_quiz_score"] is None
    assert data["total_quiz_attempts"] == 0
    assert data["average_speaking_rate"] is None
    assert data["lectures_with_speaking_rate"] == 0


def test_valid_quiz_attempts_pooled_average(metrics_test_db):
    """Quiz attempts across faculty lectures are pooled and calculated as percentage."""
    client = metrics_test_db["client"]
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]
    sub1 = metrics_test_db["sub1"]
    batch1 = metrics_test_db["batch1"]
    stu1 = metrics_test_db["stu1"]
    stu2 = metrics_test_db["stu2"]
    token = metrics_test_db["fac1_token"]

    lec1 = Lecture(
        title="Lec 1",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec1.mp4",
        status="broadcast",
    )
    lec2 = Lecture(
        title="Lec 2",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec2.mp4",
        status="broadcast",
    )
    session.add_all([lec1, lec2])
    session.commit()

    q1 = Quiz(lecture_id=lec1.id, question="Q1", options_json='["A", "B"]', correct_answer="A")
    q2 = Quiz(lecture_id=lec1.id, question="Q2", options_json='["A", "B"]', correct_answer="B")
    q3 = Quiz(lecture_id=lec2.id, question="Q3", options_json='["A", "B"]', correct_answer="A")
    session.add_all([q1, q2, q3])
    session.commit()

    # 4 attempts total across 2 students:
    # stu1 on q1: score 1 (correct)
    # stu1 on q2: score 0 (incorrect)
    # stu2 on q1: score 1 (correct)
    # stu2 on q3: score 1 (correct)
    # Correct: 3 out of 4 -> 75.0%
    att1 = QuizAttempt(student_id=stu1.id, quiz_id=q1.id, score=1, selected_answer="A")
    att2 = QuizAttempt(student_id=stu1.id, quiz_id=q2.id, score=0, selected_answer="A")
    att3 = QuizAttempt(student_id=stu2.id, quiz_id=q1.id, score=1, selected_answer="A")
    att4 = QuizAttempt(student_id=stu2.id, quiz_id=q3.id, score=1, selected_answer="A")
    session.add_all([att1, att2, att3, att4])
    session.commit()

    response = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_quiz_attempts"] == 4
    assert data["average_quiz_score"] == 75.0


def test_valid_speaking_rate_average(metrics_test_db):
    """Average speaking rate computes the arithmetic mean of positive avg_wpm."""
    client = metrics_test_db["client"]
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]
    sub1 = metrics_test_db["sub1"]
    batch1 = metrics_test_db["batch1"]
    token = metrics_test_db["fac1_token"]

    lec1 = Lecture(
        title="Lec 1",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec1.mp4",
        status="broadcast",
    )
    lec2 = Lecture(
        title="Lec 2",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec2.mp4",
        status="broadcast",
    )
    session.add_all([lec1, lec2])
    session.commit()

    # 130.0 and 150.0 -> mean is 140.0
    la1 = LectureAnalytics(
        lecture_id=lec1.id,
        avg_wpm=130.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    la2 = LectureAnalytics(
        lecture_id=lec2.id,
        avg_wpm=150.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    session.add_all([la1, la2])
    session.commit()

    response = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["lectures_with_speaking_rate"] == 2
    assert data["average_speaking_rate"] == 140.0


def test_partial_processing_ignores_unprocessed_and_invalid(metrics_test_db):
    """Partially processed lectures aggregate only valid measurements and ignore 0 or missing analytics."""
    client = metrics_test_db["client"]
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]
    sub1 = metrics_test_db["sub1"]
    batch1 = metrics_test_db["batch1"]
    token = metrics_test_db["fac1_token"]

    lec1 = Lecture(
        title="Lec 1 Valid",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec1.mp4",
        status="broadcast",
    )
    lec2 = Lecture(
        title="Lec 2 No Analytics",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec2.mp4",
        status="uploaded",
    )
    lec3 = Lecture(
        title="Lec 3 Zero WPM",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec3.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/lec3.mp4",
        status="processing",
    )
    session.add_all([lec1, lec2, lec3])
    session.commit()

    # lec1 has valid WPM (145.0), lec3 has 0.0 (invalid/unprocessed)
    la1 = LectureAnalytics(
        lecture_id=lec1.id,
        avg_wpm=145.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    la3 = LectureAnalytics(
        lecture_id=lec3.id,
        avg_wpm=0.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    session.add_all([la1, la3])
    session.commit()

    response = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total_lectures"] == 3
    assert data["broadcast_lectures"] == 1
    assert data["lectures_with_speaking_rate"] == 1
    assert data["average_speaking_rate"] == 145.0


def test_faculty_data_isolation(metrics_test_db):
    """Faculty A and Faculty B receive metrics computed strictly from their own lectures."""
    client = metrics_test_db["client"]
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]
    fac2 = metrics_test_db["fac2"]
    sub1 = metrics_test_db["sub1"]
    sub2 = metrics_test_db["sub2"]
    batch1 = metrics_test_db["batch1"]
    batch2 = metrics_test_db["batch2"]
    stu1 = metrics_test_db["stu1"]
    fac1_token = metrics_test_db["fac1_token"]
    fac2_token = metrics_test_db["fac2_token"]

    # Faculty 1 Lecture
    lec_fac1 = Lecture(
        title="Fac1 Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="fac1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/fac1.mp4",
        status="broadcast",
    )
    # Faculty 2 Lecture
    lec_fac2 = Lecture(
        title="Fac2 Lecture",
        subject_id=sub2.id,
        batch_id=batch2.id,
        faculty_id=fac2.id,
        original_filename="fac2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/fac2.mp4",
        status="broadcast",
    )
    session.add_all([lec_fac1, lec_fac2])
    session.commit()

    # Quizzes
    q_fac1 = Quiz(lecture_id=lec_fac1.id, question="Q Fac1", options_json='["A", "B"]', correct_answer="A")
    q_fac2 = Quiz(lecture_id=lec_fac2.id, question="Q Fac2", options_json='["A", "B"]', correct_answer="A")
    session.add_all([q_fac1, q_fac2])
    session.commit()

    # Quiz Attempts:
    # stu1 gets 100% on Fac1 quiz
    att_fac1 = QuizAttempt(student_id=stu1.id, quiz_id=q_fac1.id, score=1, selected_answer="A")
    # stu1 gets 0% on Fac2 quiz
    att_fac2 = QuizAttempt(student_id=stu1.id, quiz_id=q_fac2.id, score=0, selected_answer="B")
    session.add_all([att_fac1, att_fac2])

    # Analytics:
    # Fac1: 155.0 WPM
    # Fac2: 110.0 WPM
    la_fac1 = LectureAnalytics(
        lecture_id=lec_fac1.id,
        avg_wpm=155.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    la_fac2 = LectureAnalytics(
        lecture_id=lec_fac2.id,
        avg_wpm=110.0,
        wpm_by_segment_json="[]",
        word_frequency_json="{}",
        filler_word_counts_json="{}",
        keyword_frequency_json="{}",
    )
    session.add_all([la_fac1, la_fac2])
    session.commit()

    # Request as Fac1
    res1 = client.get("/faculty/dashboard-metrics", headers={"Authorization": f"Bearer {fac1_token}"})
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["total_lectures"] == 1
    assert d1["average_quiz_score"] == 100.0
    assert d1["total_quiz_attempts"] == 1
    assert d1["average_speaking_rate"] == 155.0
    assert d1["lectures_with_speaking_rate"] == 1

    # Request as Fac2
    res2 = client.get("/faculty/dashboard-metrics", headers={"Authorization": f"Bearer {fac2_token}"})
    assert res2.status_code == 200
    d2 = res2.json()
    assert d2["total_lectures"] == 1
    assert d2["average_quiz_score"] == 0.0
    assert d2["total_quiz_attempts"] == 1
    assert d2["average_speaking_rate"] == 110.0
    assert d2["lectures_with_speaking_rate"] == 1


def test_authorization_protection(metrics_test_db):
    """Endpoint rejects unauthenticated users and students with 401/403."""
    client = metrics_test_db["client"]
    stu_token = metrics_test_db["stu1_token"]

    # 1. No token -> 401
    res_no_auth = client.get("/faculty/dashboard-metrics")
    assert res_no_auth.status_code == 401

    # 2. Student token -> 403
    res_student = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": f"Bearer {stu_token}"},
    )
    assert res_student.status_code == 403

    # 3. Invalid token -> 401
    res_bad_token = client.get(
        "/faculty/dashboard-metrics",
        headers={"Authorization": "Bearer bad-token-xyz"},
    )
    assert res_bad_token.status_code == 401


def test_direct_service_get_faculty_dashboard_metrics(metrics_test_db):
    """Direct test of get_faculty_dashboard_metrics service function."""
    session = metrics_test_db["session"]
    fac1 = metrics_test_db["fac1"]

    metrics = analytics_service.get_faculty_dashboard_metrics(session, faculty_id=fac1.id)
    assert metrics.total_lectures == 0
    assert metrics.broadcast_lectures == 0
    assert metrics.average_quiz_score is None
    assert metrics.average_speaking_rate is None

