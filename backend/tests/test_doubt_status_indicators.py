import pytest
from unittest.mock import patch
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
from app.models.transcript import Transcript
from app.models.doubt import Doubt
from app.core import security


@pytest.fixture
def doubt_indicator_setup():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Seed Faculty 1 & Faculty 2
    fac1 = Faculty(
        name="Dr. Alan Turing",
        username="turing",
        password_hash=security.hash_password("Pass123!"),
    )
    fac2 = Faculty(
        name="Dr. Grace Hopper",
        username="hopper",
        password_hash=security.hash_password("Pass123!"),
    )

    # Seed Student 1 & Student 2
    stu1 = Student(
        name="Ada Lovelace",
        rollno="CS101",
        username="ada",
        password_hash=security.hash_password("Pass123!"),
    )
    stu2 = Student(
        name="Charles Babbage",
        rollno="CS102",
        username="charles",
        password_hash=security.hash_password("Pass123!"),
    )
    session.add_all([fac1, fac2, stu1, stu2])
    session.commit()

    # Seed Subject & Batch owned by Fac 1
    sub1 = Subject(name="Operating Systems", faculty_id=fac1.id)
    session.add(sub1)
    session.commit()

    batch1 = Batch(batchname="2026-A", subject_id=sub1.id)
    session.add(batch1)
    session.commit()

    # Enroll stu1 and stu2 in batch1
    enr1 = Enrollment(student_id=stu1.id, batch_id=batch1.id)
    enr2 = Enrollment(student_id=stu2.id, batch_id=batch1.id)
    session.add_all([enr1, enr2])
    session.commit()

    # Create broadcast lecture owned by fac1
    lec1 = Lecture(
        title="Intro to OS",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp3",
        file_type="audio/mp3",
        file_size=1024,
        storage_path="path/to/lec1.mp3",
        status="broadcast",
    )
    session.add(lec1)
    session.commit()

    # Completed transcript for Ask AI test
    transcript1 = Transcript(
        lecture_id=lec1.id,
        raw_text="Operating systems manage hardware and software resources.",
        corrected_text="Operating systems manage hardware and software resources.",
        status="completed",
    )
    session.add(transcript1)
    session.commit()

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db

    # Tokens
    fac1_token = security.create_access_token({"sub": str(fac1.id), "username": fac1.username, "role": "faculty"})
    fac2_token = security.create_access_token({"sub": str(fac2.id), "username": fac2.username, "role": "faculty"})
    stu1_token = security.create_access_token({"sub": str(stu1.id), "username": stu1.username, "role": "student"})
    stu2_token = security.create_access_token({"sub": str(stu2.id), "username": stu2.username, "role": "student"})

    client = TestClient(app)

    yield {
        "client": client,
        "session": session,
        "fac1": fac1,
        "fac2": fac2,
        "stu1": stu1,
        "stu2": stu2,
        "lec1": lec1,
        "fac1_headers": {"Authorization": f"Bearer {fac1_token}"},
        "fac2_headers": {"Authorization": f"Bearer {fac2_token}"},
        "stu1_headers": {"Authorization": f"Bearer {stu1_token}"},
        "stu2_headers": {"Authorization": f"Bearer {stu2_token}"},
    }

    app.dependency_overrides.clear()
    session.close()


def test_zero_doubts_on_lecture(doubt_indicator_setup):
    """1. Faculty lecture doubt count for a lecture with zero doubts returns count 0."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Check GET /lectures list
    res_list = client.get("/lectures", headers=ctx["fac1_headers"])
    assert res_list.status_code == 200
    lectures = res_list.json()
    assert len(lectures) >= 1
    target = next(l for l in lectures if l["id"] == lec_id)
    assert target["doubt_count"] == 0
    assert target["pending_doubt_count"] == 0

    # Check GET /lectures/{id}
    res_single = client.get(f"/lectures/{lec_id}", headers=ctx["fac1_headers"])
    assert res_single.status_code == 200
    single_data = res_single.json()
    assert single_data["doubt_count"] == 0
    assert single_data["pending_doubt_count"] == 0


def test_correct_total_and_pending_counts_for_multiple_doubts(doubt_indicator_setup):
    """2. Correct total and pending doubt counts after multiple doubts are submitted and answered."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Student 1 submits Doubt 1
    d1_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "What is a process?"},
        headers=ctx["stu1_headers"],
    )
    assert d1_res.status_code == 201
    d1_id = d1_res.json()["id"]

    # Student 2 submits Doubt 2
    d2_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "What is virtual memory?"},
        headers=ctx["stu2_headers"],
    )
    assert d2_res.status_code == 201

    # Faculty checks counts: 2 total, 2 pending
    res = client.get("/lectures", headers=ctx["fac1_headers"])
    assert res.status_code == 200
    target = next(l for l in res.json() if l["id"] == lec_id)
    assert target["doubt_count"] == 2
    assert target["pending_doubt_count"] == 2

    # Faculty answers Doubt 1
    ans_res = client.patch(
        f"/doubts/{d1_id}/answer",
        json={"answer": "A process is a program in execution."},
        headers=ctx["fac1_headers"],
    )
    assert ans_res.status_code == 200
    assert ans_res.json()["status"] == "answered"

    # Faculty checks counts: 2 total, 1 pending
    res2 = client.get(f"/lectures/{lec_id}", headers=ctx["fac1_headers"])
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["doubt_count"] == 2
    assert data2["pending_doubt_count"] == 1

    # Student 1 submits Doubt 3
    d3_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "How does paging work?"},
        headers=ctx["stu1_headers"],
    )
    assert d3_res.status_code == 201

    # Faculty checks counts: 3 total, 2 pending
    res3 = client.get(f"/lectures/{lec_id}", headers=ctx["fac1_headers"])
    assert res3.status_code == 200
    data3 = res3.json()
    assert data3["doubt_count"] == 3
    assert data3["pending_doubt_count"] == 2


def test_ask_ai_requests_excluded_from_counts(doubt_indicator_setup):
    """3. Ask AI requests are not saved in doubts table and excluded from doubt counts."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Baseline: 0 doubts
    res_before = client.get(f"/lectures/{lec_id}", headers=ctx["fac1_headers"])
    assert res_before.json()["doubt_count"] == 0

    # Student calls Ask AI
    with patch("app.services.generation_service.ask_ai_about_lecture", return_value="AI answer based on transcript"):
        ai_res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is an OS?"},
            headers=ctx["stu1_headers"],
        )
        assert ai_res.status_code == 200
        assert ai_res.json()["answer"] == "AI answer based on transcript"

    # Faculty checks doubt count again: still 0!
    res_after = client.get(f"/lectures/{lec_id}", headers=ctx["fac1_headers"])
    assert res_after.json()["doubt_count"] == 0
    assert res_after.json()["pending_doubt_count"] == 0


def test_answered_indicator_appears_for_student_own_answered_doubt(doubt_indicator_setup):
    """4. Persisted status is 'answered' for student's own doubt when answered by faculty."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Student submits doubt
    sub_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "Why do we need context switching?"},
        headers=ctx["stu1_headers"],
    )
    doubt_id = sub_res.json()["id"]

    # Faculty answers doubt
    client.patch(
        f"/doubts/{doubt_id}/answer",
        json={"answer": "To allow CPU multitasking between processes."},
        headers=ctx["fac1_headers"],
    )

    # Student fetches own doubts: status must be 'answered'
    doubts_res = client.get(f"/lectures/{lec_id}/doubts", headers=ctx["stu1_headers"])
    assert doubts_res.status_code == 200
    doubts = doubts_res.json()
    assert len(doubts) == 1
    assert doubts[0]["id"] == doubt_id
    assert doubts[0]["status"] == "answered"
    assert doubts[0]["answer"] == "To allow CPU multitasking between processes."


def test_pending_doubt_does_not_show_answered_indicator(doubt_indicator_setup):
    """5. Unanswered doubts have persisted status 'pending' and null answer."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Student submits doubt
    sub_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "What is scheduling latency?"},
        headers=ctx["stu1_headers"],
    )
    doubt_id = sub_res.json()["id"]

    # Student fetches own doubts: status must be 'pending'
    doubts_res = client.get(f"/lectures/{lec_id}/doubts", headers=ctx["stu1_headers"])
    assert doubts_res.status_code == 200
    doubts = doubts_res.json()
    assert len(doubts) == 1
    assert doubts[0]["id"] == doubt_id
    assert doubts[0]["status"] == "pending"
    assert doubts[0]["answer"] is None


def test_student_cannot_access_another_student_private_doubt(doubt_indicator_setup):
    """6. Student cannot see another student's private doubt or answer."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Student 1 submits doubt
    d1_res = client.post(
        f"/lectures/{lec_id}/doubts",
        json={"question": "Private question by Ada"},
        headers=ctx["stu1_headers"],
    )
    d1_id = d1_res.json()["id"]

    # Faculty answers Student 1's doubt
    client.patch(
        f"/doubts/{d1_id}/answer",
        json={"answer": "Private answer for Ada."},
        headers=ctx["fac1_headers"],
    )

    # Student 2 queries doubts for the lecture -> receives empty list!
    s2_list = client.get(f"/lectures/{lec_id}/doubts", headers=ctx["stu2_headers"])
    assert s2_list.status_code == 200
    assert len(s2_list.json()) == 0

    # Student 2 attempts direct access to Student 1's doubt by ID -> 403 Forbidden!
    s2_direct = client.get(f"/doubts/{d1_id}", headers=ctx["stu2_headers"])
    assert s2_direct.status_code == 403


def test_authorization_and_faculty_ownership_enforced(doubt_indicator_setup):
    """7. Authentication, faculty ownership, and student data protection are strictly enforced."""
    ctx = doubt_indicator_setup
    client = ctx["client"]
    lec_id = ctx["lec1"].id

    # Unauthenticated access rejected
    unauth = client.get("/lectures")
    assert unauth.status_code == 401

    # Unauthorized Faculty 2 cannot access Faculty 1's lecture doubts
    fac2_res = client.get(f"/lectures/{lec_id}/doubts", headers=ctx["fac2_headers"])
    assert fac2_res.status_code == 403

    # Student calling GET /lectures does NOT get faculty doubt count (doubt_count is None)
    stu_lec_res = client.get("/lectures", headers=ctx["stu1_headers"])
    assert stu_lec_res.status_code == 200
    stu_lectures = stu_lec_res.json()
    assert len(stu_lectures) >= 1
    assert stu_lectures[0]["doubt_count"] is None
    assert stu_lectures[0]["pending_doubt_count"] is None
