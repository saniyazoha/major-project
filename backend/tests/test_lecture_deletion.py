import pytest
import logging
from datetime import datetime, date
from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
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
from app.models.note import Note
from app.models.flashcard import Flashcard
from app.models.flashcard_progress import FlashcardProgress
from app.models.quiz import Quiz
from app.models.quiz_attempt import QuizAttempt
from app.models.glossary import Glossary
from app.models.lecture_analytics import LectureAnalytics
from app.models.doubt import Doubt
from app.models.concept_edge import ConceptEdge
from app.models.note_embedding import NoteEmbedding
from app.models.subject_glossary import SubjectGlossary
from app.core import security
from app.services import lecture_service, storage_service
from app.services.storage_service import StorageError


@pytest.fixture
def delete_setup(monkeypatch):
    mock_delete_storage = MagicMock(return_value=True)
    monkeypatch.setattr(storage_service, "delete_lecture_file", mock_delete_storage)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Seed Faculty 1 and Faculty 2
    fac1 = Faculty(
        name="Dr. Alan Turing",
        username="turing",
        password_hash=security.hash_password("Pass123!")
    )
    fac2 = Faculty(
        name="Dr. Grace Hopper",
        username="hopper",
        password_hash=security.hash_password("Pass123!")
    )
    stu1 = Student(
        name="Ada Lovelace",
        rollno="CS101",
        username="ada",
        password_hash=security.hash_password("Pass123!")
    )
    session.add_all([fac1, fac2, stu1])
    session.commit()

    # Subject 1 and Batch 1 owned by Fac 1
    sub1 = Subject(name="Operating Systems", faculty_id=fac1.id)
    session.add(sub1)
    session.commit()

    batch1 = Batch(subject_id=sub1.id, batchname="Section-A")
    session.add(batch1)
    session.commit()

    enr1 = Enrollment(student_id=stu1.id, batch_id=batch1.id)
    session.add(enr1)
    session.commit()

    fac1_token = security.create_access_token({"sub": str(fac1.id), "username": fac1.username, "role": "faculty"})
    fac2_token = security.create_access_token({"sub": str(fac2.id), "username": fac2.username, "role": "faculty"})
    stu1_token = security.create_access_token({"sub": str(stu1.id), "username": stu1.username, "role": "student"})

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield {
        "client": client,
        "session": session,
        "fac1": fac1,
        "fac2": fac2,
        "stu1": stu1,
        "sub1": sub1,
        "batch1": batch1,
        "fac1_headers": {"Authorization": f"Bearer {fac1_token}"},
        "fac2_headers": {"Authorization": f"Bearer {fac2_token}"},
        "stu1_headers": {"Authorization": f"Bearer {stu1_token}"},
        "mock_delete_storage": mock_delete_storage,
    }

    app.dependency_overrides.clear()
    session.close()


def test_delete_lecture_success_and_cascades_all_dependent_records(delete_setup):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    stu1 = delete_setup["stu1"]
    fac1_headers = delete_setup["fac1_headers"]
    mock_delete_storage = delete_setup["mock_delete_storage"]

    # 1. Create a lecture with all dependent records
    lec = Lecture(
        title="Virtual Memory and Paging",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="vm_paging.mp3",
        file_type="audio/mp3",
        file_size=1024000,
        storage_path="lectures/vm_paging_uuid_123.mp3",
        status="broadcast",
    )
    session.add(lec)
    session.commit()

    # Add child records
    transcript = Transcript(
        lecture_id=lec.id,
        raw_text="Raw lecture transcript",
        corrected_text="Corrected lecture transcript",
        status="completed",
    )
    note = Note(
        lecture_id=lec.id,
        markdown_content="# Virtual Memory Notes",
        summary_text="Summary of virtual memory",
    )
    flashcard = Flashcard(
        lecture_id=lec.id,
        question="What is a page fault?",
        answer="An interrupt when memory is not in RAM",
    )
    session.add_all([transcript, note, flashcard])
    session.commit()

    # Flashcard progress
    fc_progress = FlashcardProgress(
        student_id=stu1.id,
        flashcard_id=flashcard.id,
        ease_factor=2.5,
        interval_days=1,
        next_review_date=date.today(),
    )
    quiz = Quiz(
        lecture_id=lec.id,
        question="What is TLB?",
        options_json='["Translation Lookaside Buffer", "Total Logical Block"]',
        correct_answer="Translation Lookaside Buffer",
        explanation="TLB caches page table translations",
    )
    session.add_all([fc_progress, quiz])
    session.commit()

    # Quiz attempt
    quiz_attempt = QuizAttempt(
        student_id=stu1.id,
        quiz_id=quiz.id,
        score=1,
        selected_answer="Translation Lookaside Buffer",
    )
    glossary_item = Glossary(
        lecture_id=lec.id,
        term="Page Table",
        definition="Data structure storing virtual to physical mappings",
    )
    analytics = LectureAnalytics(
        lecture_id=lec.id,
        avg_wpm=130.0,
        wpm_by_segment_json='[]',
        word_frequency_json='{}',
        filler_word_counts_json='{}',
        keyword_frequency_json='{}',
    )
    doubt = Doubt(
        subject_id=sub1.id,
        lecture_id=lec.id,
        student_id=stu1.id,
        question="Why use multi-level paging?",
        status="pending",
    )
    concept_edge = ConceptEdge(
        lecture_id=lec.id,
        subject_id=sub1.id,
        source_term="Virtual Memory",
        target_term="Page Table",
        relationship_label="uses",
    )
    note_embedding = NoteEmbedding(
        lecture_id=lec.id,
        subject_id=sub1.id,
        chunk_text="Virtual memory mapping chunks",
        embedding=[0.1] * 384,
    )
    # Subject-level glossary term (must be preserved!)
    subj_glossary = SubjectGlossary(
        subject_id=sub1.id,
        term="Virtual Memory",
        normalized_term="virtual memory",
        definition="Subject level concept definition",
    )
    session.add_all([
        quiz_attempt, glossary_item, analytics, doubt,
        concept_edge, note_embedding, subj_glossary
    ])
    session.commit()

    lec_id = lec.id
    transcript_id = transcript.id
    note_id = note.id
    flashcard_id = flashcard.id
    fc_progress_id = fc_progress.id
    quiz_id = quiz.id
    quiz_attempt_id = quiz_attempt.id
    glossary_id = glossary_item.id
    analytics_id = analytics.id
    doubt_id = doubt.id
    concept_edge_id = concept_edge.id
    note_embedding_id = note_embedding.id
    subj_glossary_id = subj_glossary.id

    # 2. Invoke DELETE /lectures/{id} as owning faculty
    res = client.delete(f"/lectures/{lec_id}", headers=fac1_headers)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["storage_cleanup"] == "completed"
    assert "deleted successfully" in data["message"].lower()

    # 3. Verify storage cleanup was called with exact storage path
    mock_delete_storage.assert_called_once_with("lectures/vm_paging_uuid_123.mp3")

    # 4. Verify lecture and all dependent records are deleted
    assert session.query(Lecture).filter(Lecture.id == lec_id).first() is None
    assert session.query(Transcript).filter(Transcript.id == transcript_id).first() is None
    assert session.query(Note).filter(Note.id == note_id).first() is None
    assert session.query(Flashcard).filter(Flashcard.id == flashcard_id).first() is None
    assert session.query(FlashcardProgress).filter(FlashcardProgress.id == fc_progress_id).first() is None
    assert session.query(Quiz).filter(Quiz.id == quiz_id).first() is None
    assert session.query(QuizAttempt).filter(QuizAttempt.id == quiz_attempt_id).first() is None
    assert session.query(Glossary).filter(Glossary.id == glossary_id).first() is None
    assert session.query(LectureAnalytics).filter(LectureAnalytics.id == analytics_id).first() is None
    assert session.query(Doubt).filter(Doubt.id == doubt_id).first() is None
    assert session.query(ConceptEdge).filter(ConceptEdge.id == concept_edge_id).first() is None
    assert session.query(NoteEmbedding).filter(NoteEmbedding.id == note_embedding_id).first() is None

    # 5. Verify SubjectGlossary is PRESERVED
    preserved_sg = session.query(SubjectGlossary).filter(SubjectGlossary.id == subj_glossary_id).first()
    assert preserved_sg is not None
    assert preserved_sg.term == "Virtual Memory"


def test_delete_lecture_unauthorized_faculty_forbidden(delete_setup):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac2_headers = delete_setup["fac2_headers"]

    lec = Lecture(
        title="Faculty 1 Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="fac1.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/fac1.mp3",
        status="uploaded",
    )
    session.add(lec)
    session.commit()

    # Faculty 2 attempts to delete Faculty 1's lecture
    res = client.delete(f"/lectures/{lec.id}", headers=fac2_headers)
    assert res.status_code == 403
    assert "permission to delete this lecture" in res.json()["detail"].lower()

    # Verify lecture still exists
    assert session.query(Lecture).filter(Lecture.id == lec.id).first() is not None


def test_delete_lecture_student_forbidden(delete_setup):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    stu1_headers = delete_setup["stu1_headers"]

    lec = Lecture(
        title="Student Target Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="target.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/target.mp3",
        status="broadcast",
    )
    session.add(lec)
    session.commit()

    # Student attempts to delete lecture
    res = client.delete(f"/lectures/{lec.id}", headers=stu1_headers)
    assert res.status_code == 403
    assert "faculty access required" in res.json()["detail"].lower()

    # Verify lecture still exists
    assert session.query(Lecture).filter(Lecture.id == lec.id).first() is not None


def test_delete_lecture_unauthenticated_rejected(delete_setup):
    client = delete_setup["client"]
    res = client.delete("/lectures/1")
    assert res.status_code == 401


def test_delete_lecture_not_found(delete_setup):
    client = delete_setup["client"]
    fac1_headers = delete_setup["fac1_headers"]

    res = client.delete("/lectures/999999", headers=fac1_headers)
    assert res.status_code == 404
    assert "lecture not found" in res.json()["detail"].lower()


def test_delete_lecture_storage_deletion_happens_after_db_commit(delete_setup, monkeypatch):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac1_headers = delete_setup["fac1_headers"]

    lec = Lecture(
        title="Commit Order Test Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="order.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/order_test.mp3",
        status="draft",
    )
    session.add(lec)
    session.commit()
    lec_id = lec.id

    db_was_committed_before_storage = False

    def tracked_delete_storage(storage_path):
        nonlocal db_was_committed_before_storage
        # Inside delete_lecture_file callback, verify DB transaction has already committed deletion
        session.expire_all()
        persisted_lec = session.query(Lecture).filter(Lecture.id == lec_id).first()
        if persisted_lec is None:
            db_was_committed_before_storage = True
        return True

    monkeypatch.setattr(storage_service, "delete_lecture_file", tracked_delete_storage)

    res = client.delete(f"/lectures/{lec_id}", headers=fac1_headers)
    assert res.status_code == 200
    assert db_was_committed_before_storage is True
    assert res.json()["storage_cleanup"] == "completed"


def test_delete_lecture_database_commit_failure_rolls_back_and_skips_storage(delete_setup, monkeypatch):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac1_headers = delete_setup["fac1_headers"]
    mock_delete_storage = delete_setup["mock_delete_storage"]

    lec = Lecture(
        title="Commit Failure Test Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="fail_commit.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/fail_commit.mp3",
        status="broadcast",
    )
    session.add(lec)
    session.commit()

    transcript = Transcript(
        lecture_id=lec.id,
        raw_text="Transcript to preserve on commit failure",
        status="completed",
    )
    session.add(transcript)
    session.commit()

    lec_id = lec.id
    transcript_id = transcript.id

    def failing_commit(*args, **kwargs):
        raise Exception("Simulated DB commit disk failure")

    # Monkeypatch commit on Session class during the deletion request
    with monkeypatch.context() as m:
        m.setattr(Session, "commit", failing_commit)
        res = client.delete(f"/lectures/{lec_id}", headers=fac1_headers)

    assert res.status_code == 500
    assert "database_error: simulated db commit disk failure" in res.json()["detail"].lower()

    # Storage deletion must NEVER be called when DB commit fails
    mock_delete_storage.assert_not_called()

    # Database records must still exist (rolled back)
    session.expire_all()
    assert session.query(Lecture).filter(Lecture.id == lec_id).first() is not None
    assert session.query(Transcript).filter(Transcript.id == transcript_id).first() is not None


def test_delete_lecture_storage_failure_after_db_commit_preserves_deletion_and_logs_orphan(delete_setup, monkeypatch, caplog):
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac1_headers = delete_setup["fac1_headers"]

    # Mock storage deletion to fail
    def failing_delete(storage_path):
        raise StorageError("Supabase Storage timeout error")

    monkeypatch.setattr(storage_service, "delete_lecture_file", failing_delete)

    lec = Lecture(
        title="Storage Failure Test Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="storage_fail.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/storage_fail.mp3",
        status="draft",
    )
    session.add(lec)
    session.commit()

    transcript = Transcript(
        lecture_id=lec.id,
        raw_text="Transcript to delete with lecture",
        status="completed",
    )
    session.add(transcript)
    session.commit()

    lec_id = lec.id

    logged_warnings = []
    def capture_warning(msg, *args, **kwargs):
        logged_warnings.append(str(msg))

    monkeypatch.setattr(lecture_service.logger, "warning", capture_warning)
    res = client.delete(f"/lectures/{lec_id}", headers=fac1_headers)

    # API response must be honest: 200 OK, lecture deleted, storage_cleanup failed
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["storage_cleanup"] == "failed"
    assert "audio storage cleanup is pending or failed" in data["message"].lower()
    assert "warning" in data

    # Database verification: Lecture is DELETED (not rolled back)
    session.expire_all()
    assert session.query(Lecture).filter(Lecture.id == lec_id).first() is None
    assert session.query(Transcript).filter(Transcript.lecture_id == lec_id).first() is None

    # Server log verification: Orphaned storage path must be logged
    assert any("lectures/storage_fail.mp3" in msg for msg in logged_warnings)
    assert any("orphaned path" in msg.lower() for msg in logged_warnings)


def test_delete_lecture_cleans_exclusive_graph_data_and_preserves_shared_concepts_and_subject_glossary(delete_setup):
    """Verify that deleting a lecture removes its exclusive knowledge graph nodes and edges,

    preserves concepts shared with other remaining lectures, preserves other lectures' edges,
    and leaves subject-level glossary records completely untouched.
    """
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac1_headers = delete_setup["fac1_headers"]
    stu1_headers = delete_setup["stu1_headers"]

    # 1. Create two broadcast lectures for sub1
    lec1 = Lecture(
        title="Lecture 1: Paging and Page Tables",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec1.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/lec1.mp3",
        status="broadcast",
    )
    lec2 = Lecture(
        title="Lecture 2: Segmentation and Memory Addressing",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="lec2.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/lec2.mp3",
        status="broadcast",
    )
    session.add_all([lec1, lec2])
    session.commit()

    # 2. Add Lecture 1 specific edges and glossary
    ce1_1 = ConceptEdge(
        lecture_id=lec1.id,
        subject_id=sub1.id,
        source_term="Paging",
        target_term="Page Table",
        relationship_label="uses",
    )
    ce1_2 = ConceptEdge(
        lecture_id=lec1.id,
        subject_id=sub1.id,
        source_term="Page Table",
        target_term="Memory Address",
        relationship_label="maps to",
    )
    g1_1 = Glossary(lecture_id=lec1.id, term="Paging", definition="Virtual memory method")
    g1_2 = Glossary(lecture_id=lec1.id, term="Page Table", definition="Page table structure")
    g1_3 = Glossary(lecture_id=lec1.id, term="Memory Address", definition="Location in RAM")

    # 3. Add Lecture 2 specific edges and glossary (shares 'Memory Address')
    ce2_1 = ConceptEdge(
        lecture_id=lec2.id,
        subject_id=sub1.id,
        source_term="Segmentation",
        target_term="Memory Address",
        relationship_label="calculates",
    )
    g2_1 = Glossary(lecture_id=lec2.id, term="Segmentation", definition="Segment memory method")
    g2_2 = Glossary(lecture_id=lec2.id, term="Memory Address", definition="Location in RAM")

    # 4. Add SubjectGlossary records for all concepts
    sg1 = SubjectGlossary(subject_id=sub1.id, term="Paging", normalized_term="paging", definition="Subject paging def")
    sg2 = SubjectGlossary(subject_id=sub1.id, term="Page Table", normalized_term="page table", definition="Subject page table def")
    sg3 = SubjectGlossary(subject_id=sub1.id, term="Memory Address", normalized_term="memory address", definition="Subject memory address def")
    sg4 = SubjectGlossary(subject_id=sub1.id, term="Segmentation", normalized_term="segmentation", definition="Subject segmentation def")

    session.add_all([ce1_1, ce1_2, g1_1, g1_2, g1_3, ce2_1, g2_1, g2_2, sg1, sg2, sg3, sg4])
    session.commit()

    lec1_id = lec1.id
    lec2_id = lec2.id

    # 5. Pre-deletion verification: both faculty and student see all 4 nodes and 3 edges
    pre_fac = client.get(f"/subjects/{sub1.id}/graph", headers=fac1_headers)
    assert pre_fac.status_code == 200
    pre_fac_nodes = {n["label"] for n in pre_fac.json()["nodes"]}
    assert pre_fac_nodes == {"Paging", "Page Table", "Memory Address", "Segmentation"}
    assert len(pre_fac.json()["edges"]) == 3

    # 6. Delete Lecture 1
    del_res = client.delete(f"/lectures/{lec1_id}", headers=fac1_headers)
    assert del_res.status_code == 200

    # 7. Post-deletion verification for Faculty:
    # Exclusive nodes ('Paging', 'Page Table') and edges must be deleted.
    # Shared concept ('Memory Address') and Lecture 2 concept ('Segmentation') and edge must remain!
    post_fac = client.get(f"/subjects/{sub1.id}/graph", headers=fac1_headers)
    assert post_fac.status_code == 200
    post_fac_data = post_fac.json()
    post_fac_nodes = {n["label"] for n in post_fac_data["nodes"]}

    assert "Paging" not in post_fac_nodes, "Exclusive concept 'Paging' should be deleted from graph"
    assert "Page Table" not in post_fac_nodes, "Exclusive concept 'Page Table' should be deleted from graph"
    assert "Memory Address" in post_fac_nodes, "Shared concept 'Memory Address' must be preserved"
    assert "Segmentation" in post_fac_nodes, "Lecture 2 concept 'Segmentation' must be preserved"
    assert post_fac_nodes == {"Memory Address", "Segmentation"}

    # Edges check: only Lecture 2 edge remains
    assert len(post_fac_data["edges"]) == 1
    rem_edge = post_fac_data["edges"][0]
    assert rem_edge["source"] == "Segmentation"
    assert rem_edge["target"] == "Memory Address"
    assert rem_edge["label"] == "calculates"

    # 8. Post-deletion verification for Student:
    post_stu = client.get(f"/subjects/{sub1.id}/graph", headers=stu1_headers)
    assert post_stu.status_code == 200
    post_stu_data = post_stu.json()
    post_stu_nodes = {n["label"] for n in post_stu_data["nodes"]}
    assert post_stu_nodes == {"Memory Address", "Segmentation"}
    assert len(post_stu_data["edges"]) == 1

    # 9. Verify SubjectGlossary remains 100% UNTOUCHED in PostgreSQL database
    session.expire_all()
    preserved_sg_terms = {
        sg.term
        for sg in session.query(SubjectGlossary).filter(SubjectGlossary.subject_id == sub1.id).all()
    }
    assert preserved_sg_terms == {"Paging", "Page Table", "Memory Address", "Segmentation"}

    # 10. Verify ConceptEdges in database
    lec1_db_edges = session.query(ConceptEdge).filter(ConceptEdge.lecture_id == lec1_id).all()
    assert len(lec1_db_edges) == 0, "Lecture 1 edges must be deleted from database"

    lec2_db_edges = session.query(ConceptEdge).filter(ConceptEdge.lecture_id == lec2_id).all()
    assert len(lec2_db_edges) == 1, "Lecture 2 edge must remain in database"


def test_delete_lecture_db_commit_failure_preserves_all_graph_records(delete_setup, monkeypatch):
    """Verify that if database commit fails during lecture deletion,

    all knowledge graph concept edges and nodes remain completely intact.
    """
    session = delete_setup["session"]
    client = delete_setup["client"]
    fac1 = delete_setup["fac1"]
    sub1 = delete_setup["sub1"]
    batch1 = delete_setup["batch1"]
    fac1_headers = delete_setup["fac1_headers"]

    lec = Lecture(
        title="Atomic Graph Lecture",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="atomic.mp3",
        file_type="audio/mp3",
        file_size=500000,
        storage_path="lectures/atomic.mp3",
        status="broadcast",
    )
    session.add(lec)
    session.commit()

    edge = ConceptEdge(
        lecture_id=lec.id,
        subject_id=sub1.id,
        source_term="Atomic Concept A",
        target_term="Atomic Concept B",
        relationship_label="connects",
    )
    g1 = Glossary(lecture_id=lec.id, term="Atomic Concept A", definition="Def A")
    g2 = Glossary(lecture_id=lec.id, term="Atomic Concept B", definition="Def B")
    session.add_all([edge, g1, g2])
    session.commit()

    lec_id = lec.id
    edge_id = edge.id

    def failing_commit(*args, **kwargs):
        raise Exception("Simulated DB commit error during atomic delete")

    with monkeypatch.context() as m:
        m.setattr(Session, "commit", failing_commit)
        res = client.delete(f"/lectures/{lec_id}", headers=fac1_headers)

    assert res.status_code == 500
    assert "database_error" in res.json()["detail"].lower()

    # Verify rollback: edge and glossary still exist in database
    session.expire_all()
    db_edge = session.query(ConceptEdge).filter(ConceptEdge.id == edge_id).first()
    assert db_edge is not None
    assert db_edge.source_term == "Atomic Concept A"
    assert db_edge.target_term == "Atomic Concept B"
    assert db_edge.relationship_label == "connects"

    # Verify knowledge graph endpoint still returns the concepts and edge
    graph_res = client.get(f"/subjects/{sub1.id}/graph", headers=fac1_headers)
    assert graph_res.status_code == 200
    graph_data = graph_res.json()
    graph_nodes = {n["label"] for n in graph_data["nodes"]}
    assert "Atomic Concept A" in graph_nodes
    assert "Atomic Concept B" in graph_nodes
    assert any(e["label"] == "connects" for e in graph_data["edges"])

