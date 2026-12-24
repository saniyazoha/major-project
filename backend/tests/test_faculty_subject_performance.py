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
from app.models.doubt import Doubt
from app.core import security


@pytest.fixture
def subject_perf_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Seed 2 Faculty members
    fac1 = Faculty(name="Dr. Alan Turing", username="turing", password_hash=security.hash_password("Pass123!"))
    fac2 = Faculty(name="Dr. Grace Hopper", username="hopper", password_hash=security.hash_password("Pass123!"))
    session.add_all([fac1, fac2])
    session.commit()

    # Fac 1 subjects
    sub1_fac1 = Subject(name="Operating Systems", faculty_id=fac1.id)
    sub2_fac1 = Subject(name="Algorithms", faculty_id=fac1.id)

    # Fac 2 subject
    sub1_fac2 = Subject(name="Compilers", faculty_id=fac2.id)
    session.add_all([sub1_fac1, sub2_fac1, sub1_fac2])
    session.commit()

    # Batches
    b1 = Batch(batchname="OS-Batch-A", subject_id=sub1_fac1.id)
    b2 = Batch(batchname="Algo-Batch-A", subject_id=sub2_fac1.id)
    b3 = Batch(batchname="Comp-Batch-A", subject_id=sub1_fac2.id)
    session.add_all([b1, b2, b3])
    session.commit()

    # Lectures under sub1 (fac1): 2 lectures
    lec1_s1 = Lecture(
        title="OS Intro",
        subject_id=sub1_fac1.id,
        batch_id=b1.id,
        faculty_id=fac1.id,
        original_filename="os1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/os1.mp4",
        status="broadcast",
    )
    lec2_s1 = Lecture(
        title="OS Memory",
        subject_id=sub1_fac1.id,
        batch_id=b1.id,
        faculty_id=fac1.id,
        original_filename="os2.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/os2.mp4",
        status="uploaded",
    )

    # Lecture under sub2 (fac1): 1 lecture
    lec1_s2 = Lecture(
        title="Algo Sorting",
        subject_id=sub2_fac1.id,
        batch_id=b2.id,
        faculty_id=fac1.id,
        original_filename="algo1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/algo1.mp4",
        status="broadcast",
    )

    # Lecture under sub1 (fac2): 1 lecture
    lec1_fac2 = Lecture(
        title="Compilers Parsing",
        subject_id=sub1_fac2.id,
        batch_id=b3.id,
        faculty_id=fac2.id,
        original_filename="comp1.mp4",
        file_type="video/mp4",
        file_size=1024,
        storage_path="/path/comp1.mp4",
        status="broadcast",
    )
    session.add_all([lec1_s1, lec2_s1, lec1_s2, lec1_fac2])
    session.commit()

    # Add a doubt to lec1_s1
    stu = Student(name="Ada", rollno="CS101", username="ada", password_hash=security.hash_password("Pass123!"))
    session.add(stu)
    session.commit()
    d1 = Doubt(
        subject_id=sub1_fac1.id,
        lecture_id=lec1_s1.id,
        student_id=stu.id,
        question="What is page replacement?",
        status="pending",
    )
    session.add(d1)
    session.commit()

    fac1_token = security.create_access_token({"sub": str(fac1.id), "username": fac1.username, "role": "faculty"})
    fac2_token = security.create_access_token({"sub": str(fac2.id), "username": fac2.username, "role": "faculty"})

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
        "sub1_fac1": sub1_fac1,
        "sub2_fac1": sub2_fac1,
        "sub1_fac2": sub1_fac2,
        "fac1_token": fac1_token,
        "fac2_token": fac2_token,
    }

    app.dependency_overrides.clear()
    session.close()


def test_get_subjects_returns_accurate_lecture_count(subject_perf_db):
    """GET /subjects includes accurate lecture_count for each subject without extra queries."""
    client = subject_perf_db["client"]
    token = subject_perf_db["fac1_token"]

    res = client.get("/subjects", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    subjects = res.json()
    assert len(subjects) == 2

    subj_map = {s["name"]: s["lecture_count"] for s in subjects}
    assert subj_map["Operating Systems"] == 2
    assert subj_map["Algorithms"] == 1


def test_get_lectures_subject_filter(subject_perf_db):
    """GET /lectures?subject_id={id} filters lectures strictly to the specified subject."""
    client = subject_perf_db["client"]
    token = subject_perf_db["fac1_token"]
    sub1 = subject_perf_db["sub1_fac1"]

    res = client.get(f"/lectures?subject_id={sub1.id}", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    lectures = res.json()
    assert len(lectures) == 2
    assert all(l["subject_id"] == sub1.id for l in lectures)

    # Verify doubt statistics are preserved
    lec1 = next(l for l in lectures if l["title"] == "OS Intro")
    assert lec1["doubt_count"] == 1
    assert lec1["pending_doubt_count"] == 1


def test_get_lectures_data_isolation_between_faculty(subject_perf_db):
    """Faculty cannot access another faculty's lectures by passing foreign subject_id."""
    client = subject_perf_db["client"]
    fac1_token = subject_perf_db["fac1_token"]
    fac2_sub = subject_perf_db["sub1_fac2"]

    # Fac 1 attempts to query Fac 2's subject
    res = client.get(f"/lectures?subject_id={fac2_sub.id}", headers={"Authorization": f"Bearer {fac1_token}"})
    assert res.status_code == 200
    lectures = res.json()
    assert len(lectures) == 0, "Faculty 1 must receive empty list when querying subject belonging to Faculty 2"


def test_unfiltered_get_lectures_preserves_dashboard_behavior(subject_perf_db):
    """Unfiltered GET /lectures continues to return all lectures owned by faculty."""
    client = subject_perf_db["client"]
    token = subject_perf_db["fac1_token"]

    res = client.get("/lectures", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    lectures = res.json()
    assert len(lectures) == 3
