import pytest
from datetime import timedelta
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
from app.models.enrollment import Enrollment
from app.models.lecture import Lecture
from app.core import security


@pytest.fixture
def session_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = TestingSessionLocal()

    # 1. Create Faculty
    faculty = Faculty(
        name="Prof. Alan Turing",
        username="turing",
        password_hash=security.hash_password("Turing123!"),
        email="turing@university.edu",
    )
    db.add(faculty)
    db.commit()
    db.refresh(faculty)

    # 2. Create Students: Student 1 (enrolled), Student 2 (other student)
    student1 = Student(
        name="keerti",
        username="keerti",
        rollno="2BA23CS048",
        password_hash=security.hash_password("Keerti123!"),
        email="keerti@student.edu",
    )
    student2 = Student(
        name="ada lovelace",
        username="ada",
        rollno="2BA23CS001",
        password_hash=security.hash_password("Ada123!Key"),
        email="ada@student.edu",
    )
    db.add_all([student1, student2])
    db.commit()
    db.refresh(student1)
    db.refresh(student2)

    # 3. Create Subject and Batch
    subject = Subject(name="Operating Systems", faculty_id=faculty.id)
    db.add(subject)
    db.commit()
    db.refresh(subject)

    batch = Batch(subject_id=subject.id, batchname="Batch A")
    db.add(batch)
    db.commit()
    db.refresh(batch)

    # 4. Enroll Student 1 in Batch A
    enrollment = Enrollment(student_id=student1.id, batch_id=batch.id)
    db.add(enrollment)
    db.commit()

    # 5. Create Lectures:
    # Lecture 1: broadcast
    lec_broadcast = Lecture(
        title="OS Introduction",
        subject_id=subject.id,
        batch_id=batch.id,
        faculty_id=faculty.id,
        original_filename="intro.mp3",
        file_type="audio/mp3",
        file_size=1024 * 1024 * 5,
        storage_path="lectures/intro.mp3",
        status="broadcast",
    )
    # Lecture 2: uploaded (not broadcast)
    lec_uploaded = Lecture(
        title="Processes and Threads",
        subject_id=subject.id,
        batch_id=batch.id,
        faculty_id=faculty.id,
        original_filename="proc.mp3",
        file_type="audio/mp3",
        file_size=1024 * 1024 * 6,
        storage_path="lectures/proc.mp3",
        status="uploaded",
    )
    # Lecture 3: draft (not broadcast)
    lec_draft = Lecture(
        title="Memory Management",
        subject_id=subject.id,
        batch_id=batch.id,
        faculty_id=faculty.id,
        original_filename="mem.mp3",
        file_type="audio/mp3",
        file_size=1024 * 1024 * 7,
        storage_path="lectures/mem.mp3",
        status="draft",
    )
    # Lecture 4: mixed-case Broadcast
    lec_case = Lecture(
        title="File Systems",
        subject_id=subject.id,
        batch_id=batch.id,
        faculty_id=faculty.id,
        original_filename="fs.mp3",
        file_type="audio/mp3",
        file_size=1024 * 1024 * 8,
        storage_path="lectures/fs.mp3",
        status="Broadcast",
    )
    db.add_all([lec_broadcast, lec_uploaded, lec_draft, lec_case])
    db.commit()
    db.refresh(lec_broadcast)
    db.refresh(lec_uploaded)
    db.refresh(lec_draft)
    db.refresh(lec_case)

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield {
        "client": client,
        "faculty": faculty,
        "student1": student1,
        "student2": student2,
        "batch": batch,
        "lec_broadcast": lec_broadcast,
        "lec_uploaded": lec_uploaded,
        "lec_draft": lec_draft,
        "lec_case": lec_case,
    }

    app.dependency_overrides.clear()
    db.close()
    Base.metadata.drop_all(bind=engine)


# ============================================================================
# PART A & B: Session Restoration, Expiration, and Identity
# ============================================================================

def test_session_restoration_student_me(session_client):
    """Student profile restoration returns verified identity."""
    client = session_client["client"]
    student = session_client["student1"]

    token = security.create_access_token({"sub": str(student.id), "role": "student"})
    res = client.get("/auth/student/me", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 200
    data = res.json()
    assert data["id"] == student.id
    assert data["name"] == "keerti"
    assert data["username"] == "keerti"
    assert data["role"] == "student"
    assert data["rollno"] == "2BA23CS048"
    assert data["email"] == "keerti@student.edu"


def test_session_restoration_faculty_me(session_client):
    """Faculty profile restoration returns verified identity."""
    client = session_client["client"]
    faculty = session_client["faculty"]

    token = security.create_access_token({"sub": str(faculty.id), "role": "faculty"})
    res = client.get("/auth/faculty/me", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 200
    data = res.json()
    assert data["id"] == faculty.id
    assert data["name"] == "Prof. Alan Turing"
    assert data["username"] == "turing"
    assert data["role"] == "faculty"
    assert data["email"] == "turing@university.edu"


def test_session_expired_token_rejected(session_client):
    """Expired JWT token returns HTTP 401."""
    client = session_client["client"]
    student = session_client["student1"]

    # Create expired token (negative delta)
    expired_token = security.create_access_token(
        {"sub": str(student.id), "role": "student"},
        expires_delta=timedelta(minutes=-10)
    )
    res = client.get("/auth/student/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert res.status_code == 401
    assert "Invalid or expired token" in res.json().get("detail", "")


def test_session_invalid_token_signature_rejected(session_client):
    """Token signed with wrong key returns HTTP 401."""
    client = session_client["client"]
    import jwt

    fake_token = jwt.encode({"sub": "1", "role": "student"}, "wrong-secret-key", algorithm="HS256")
    res = client.get("/auth/student/me", headers={"Authorization": f"Bearer {fake_token}"})
    assert res.status_code == 401


def test_session_missing_token_rejected(session_client):
    """Unauthenticated request to protected me endpoint returns HTTP 401."""
    client = session_client["client"]
    res = client.get("/auth/student/me")
    assert res.status_code == 401


def test_session_cross_role_student_on_faculty_endpoint(session_client):
    """Student token on faculty endpoint returns HTTP 403."""
    client = session_client["client"]
    student = session_client["student1"]

    token = security.create_access_token({"sub": str(student.id), "role": "student"})
    res = client.get("/auth/faculty/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403
    assert "Faculty access required" in res.json().get("detail", "")


def test_session_cross_role_faculty_on_student_endpoint(session_client):
    """Faculty token on student endpoint returns HTTP 403."""
    client = session_client["client"]
    faculty = session_client["faculty"]

    token = security.create_access_token({"sub": str(faculty.id), "role": "faculty"})
    res = client.get("/auth/student/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403
    assert "Student access required" in res.json().get("detail", "")


# ============================================================================
# PART C: Student Lecture Visibility and Direct Access
# ============================================================================

def test_student_lecture_list_filtering(session_client):
    """Student lecture list ONLY returns broadcast lectures (uploaded/draft excluded)."""
    client = session_client["client"]
    student = session_client["student1"]

    token = security.create_access_token({"sub": str(student.id), "role": "student"})
    res = client.get("/lectures", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 200
    lectures = res.json()
    lecture_ids = [l["id"] for l in lectures]

    # Must contain broadcast lectures (intro and case-insensitive fs)
    assert session_client["lec_broadcast"].id in lecture_ids
    assert session_client["lec_case"].id in lecture_ids

    # MUST NOT contain uploaded or draft lectures
    assert session_client["lec_uploaded"].id not in lecture_ids
    assert session_client["lec_draft"].id not in lecture_ids


def test_student_direct_access_to_unbroadcast_lecture_denied(session_client):
    """Student direct access to unbroadcast lecture returns HTTP 403."""
    client = session_client["client"]
    student = session_client["student1"]

    token = security.create_access_token({"sub": str(student.id), "role": "student"})

    # Try uploaded lecture
    res_uploaded = client.get(
        f"/lectures/{session_client['lec_uploaded'].id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res_uploaded.status_code == 403
    assert "Access denied" in res_uploaded.json().get("detail", "")

    # Try draft lecture
    res_draft = client.get(
        f"/lectures/{session_client['lec_draft'].id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res_draft.status_code == 403
    assert "Access denied" in res_draft.json().get("detail", "")


def test_student_direct_access_to_broadcast_lecture_allowed(session_client):
    """Student direct access to broadcast lecture succeeds with 200."""
    client = session_client["client"]
    student = session_client["student1"]

    token = security.create_access_token({"sub": str(student.id), "role": "student"})
    res = client.get(
        f"/lectures/{session_client['lec_broadcast'].id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res.status_code == 200
    assert res.json()["id"] == session_client["lec_broadcast"].id


def test_student_non_enrolled_access_denied(session_client):
    """Student not enrolled in the lecture batch is denied access."""
    client = session_client["client"]
    student2 = session_client["student2"]  # Not enrolled

    token = security.create_access_token({"sub": str(student2.id), "role": "student"})
    res = client.get(
        f"/lectures/{session_client['lec_broadcast'].id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res.status_code == 403


def test_faculty_sees_all_owned_lectures(session_client):
    """Faculty retains access to all owned lectures regardless of broadcast status."""
    client = session_client["client"]
    faculty = session_client["faculty"]

    token = security.create_access_token({"sub": str(faculty.id), "role": "faculty"})

    # List endpoint returns all 4 lectures
    res_list = client.get("/lectures", headers={"Authorization": f"Bearer {token}"})
    assert res_list.status_code == 200
    lecture_ids = [l["id"] for l in res_list.json()]
    assert session_client["lec_broadcast"].id in lecture_ids
    assert session_client["lec_uploaded"].id in lecture_ids
    assert session_client["lec_draft"].id in lecture_ids
    assert session_client["lec_case"].id in lecture_ids

    # Detail access to unbroadcast lecture succeeds for owning faculty
    res_detail = client.get(
        f"/lectures/{session_client['lec_uploaded'].id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res_detail.status_code == 200
    assert res_detail.json()["id"] == session_client["lec_uploaded"].id

