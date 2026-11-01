import pytest
from app.models.doubt import Doubt
from tests.test_doubt_routes import doubt_setup


def test_faculty_receives_doubts_for_owned_lectures(doubt_setup):
    """Test 1: Owning faculty member receives doubts submitted on their lectures."""
    client = doubt_setup["client"]
    lec1 = doubt_setup["lec1_broadcast"]
    fac1_headers = doubt_setup["fac1_headers"]
    stu1_headers = doubt_setup["stu1_headers"]
    stu2_headers = doubt_setup["stu2_headers"]

    # Student 1 submits doubt on Faculty 1's lecture
    res1 = client.post(
        f"/lectures/{lec1.id}/doubts",
        json={"question": "What is preemptive scheduling?"},
        headers=stu1_headers,
    )
    assert res1.status_code == 201

    # Student 2 submits doubt on Faculty 1's lecture
    res2 = client.post(
        f"/lectures/{lec1.id}/doubts",
        json={"question": "Can deadlock occur with 1 resource?"},
        headers=stu2_headers,
    )
    assert res2.status_code == 201

    # Faculty 1 calls GET /faculty/doubts
    fac_res = client.get("/faculty/doubts", headers=fac1_headers)
    assert fac_res.status_code == 200
    doubts = fac_res.json()

    assert len(doubts) == 2
    questions = [d["question"] for d in doubts]
    assert "What is preemptive scheduling?" in questions
    assert "Can deadlock occur with 1 resource?" in questions

    # Verify lecture and subject information is present for in-app display
    first = doubts[0]
    assert first["lecture_id"] == lec1.id
    assert first["lecture_title"] == "Intro to OS"
    assert first["subject_name"] == "Operating Systems"
    assert first["status"] == "pending"
    assert first["student_name"] in ["Ada Lovelace", "Charles Babbage"]


def test_faculty_cannot_see_doubts_for_other_faculty_lectures(doubt_setup):
    """Test 2: Notifications/doubts remain strictly isolated between faculty accounts."""
    client = doubt_setup["client"]
    lec1 = doubt_setup["lec1_broadcast"]  # owned by Fac 1
    lec2 = doubt_setup["lec2_broadcast"]  # owned by Fac 2
    fac1_headers = doubt_setup["fac1_headers"]
    fac2_headers = doubt_setup["fac2_headers"]
    stu1_headers = doubt_setup["stu1_headers"]
    stu3_headers = doubt_setup["stu3_headers"]

    # Student 1 asks doubt on Fac 1 lecture
    client.post(
        f"/lectures/{lec1.id}/doubts",
        json={"question": "Doubt for Fac 1"},
        headers=stu1_headers,
    )

    # Student 3 asks doubt on Fac 2 lecture
    client.post(
        f"/lectures/{lec2.id}/doubts",
        json={"question": "Doubt for Fac 2"},
        headers=stu3_headers,
    )

    # Fac 1 should ONLY see doubts for Fac 1 lectures
    fac1_res = client.get("/faculty/doubts", headers=fac1_headers)
    assert fac1_res.status_code == 200
    fac1_doubts = fac1_res.json()
    assert len(fac1_doubts) == 1
    assert fac1_doubts[0]["question"] == "Doubt for Fac 1"
    assert fac1_doubts[0]["lecture_id"] == lec1.id

    # Fac 2 should ONLY see doubts for Fac 2 lectures
    fac2_res = client.get("/faculty/doubts", headers=fac2_headers)
    assert fac2_res.status_code == 200
    fac2_doubts = fac2_res.json()
    assert len(fac2_doubts) == 1
    assert fac2_doubts[0]["question"] == "Doubt for Fac 2"
    assert fac2_doubts[0]["lecture_id"] == lec2.id


def test_student_forbidden_from_faculty_doubts_endpoint(doubt_setup):
    """Test 3: Students cannot access the faculty doubts notification endpoint."""
    client = doubt_setup["client"]
    stu1_headers = doubt_setup["stu1_headers"]

    res = client.get("/faculty/doubts", headers=stu1_headers)
    assert res.status_code == 403
    assert "Faculty access required" in res.json()["detail"]


def test_unauthenticated_forbidden_from_faculty_doubts_endpoint(doubt_setup):
    """Test 4: Unauthenticated requests are rejected with 401."""
    client = doubt_setup["client"]
    res = client.get("/faculty/doubts")
    assert res.status_code == 401


def test_faculty_with_no_doubts_returns_empty_list(doubt_setup):
    """Test 5: Faculty with lectures but no doubts receives an empty list."""
    client = doubt_setup["client"]
    fac2_headers = doubt_setup["fac2_headers"]

    res = client.get("/faculty/doubts", headers=fac2_headers)
    assert res.status_code == 200
    assert res.json() == []


def test_faculty_doubts_reflects_answered_status(doubt_setup):
    """Test 6: Answering a doubt updates the status returned by /faculty/doubts."""
    client = doubt_setup["client"]
    lec1 = doubt_setup["lec1_broadcast"]
    fac1_headers = doubt_setup["fac1_headers"]
    stu1_headers = doubt_setup["stu1_headers"]

    # Student asks doubt
    create_res = client.post(
        f"/lectures/{lec1.id}/doubts",
        json={"question": "What is TLB?"},
        headers=stu1_headers,
    )
    doubt_id = create_res.json()["id"]

    # Faculty answers doubt
    ans_res = client.patch(
        f"/doubts/{doubt_id}/answer",
        json={"answer": "TLB is a translation lookaside buffer."},
        headers=fac1_headers,
    )
    assert ans_res.status_code == 200

    # Query /faculty/doubts
    fac_res = client.get("/faculty/doubts", headers=fac1_headers)
    assert fac_res.status_code == 200
    doubts = fac_res.json()
    matching = [d for d in doubts if d["id"] == doubt_id]
    assert len(matching) == 1
    assert matching[0]["status"] == "answered"
    assert matching[0]["answer"] == "TLB is a translation lookaside buffer."

