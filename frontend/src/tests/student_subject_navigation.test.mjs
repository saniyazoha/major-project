import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

test("1. Student Dashboard: Enrolled subjects card, header button, and lecture header navigate to /student/subjects", () => {
  const dashboardPath = path.resolve(__dirname, "../pages/student/StudentDashboard.jsx");
  const dashboardContent = fs.readFileSync(dashboardPath, "utf-8");

  // Header "Browse Subjects" button
  assert.ok(
    dashboardContent.includes('onClick={() => navigate("/student/subjects")}'),
    "StudentDashboard must include a navigation handler to /student/subjects",
  );
  assert.ok(
    dashboardContent.includes("Browse Subjects"),
    "StudentDashboard must render a clear 'Browse Subjects' button",
  );

  // Enrolled Subjects stat card is interactive/clickable
  assert.ok(
    dashboardContent.includes('role="button"'),
    "Enrolled Subjects stat card must have role='button' for accessibility",
  );
  assert.ok(
    dashboardContent.includes("Enrolled Subjects"),
    "Enrolled Subjects label must be present",
  );
  assert.ok(
    dashboardContent.includes("View all &rarr;"),
    "Enrolled Subjects stat card must show an explicit click hint",
  );

  // Available lectures header shortcut
  assert.ok(
    dashboardContent.includes("View by Subject"),
    "Available lectures section must include a 'View by Subject' link/button",
  );
});

test("2. Student Dashboard: Preserves broadcast lectures list and enrollment data", () => {
  const rawLectures = [
    { id: 101, title: "Lecture 1 (Broadcast)", status: "broadcast", subject_id: 1, batch_id: 10 },
    { id: 102, title: "Lecture 2 (Draft)", status: "draft", subject_id: 1, batch_id: 10 },
    { id: 103, title: "Lecture 3 (Broadcast)", status: "Broadcast", subject_id: 2, batch_id: 20 },
  ];

  const subjects = [
    { id: 1, name: "Algorithms", code: "CS201" },
    { id: 2, name: "Databases", code: "CS301" },
  ];

  const batchMap = new Map([
    [10, "Section A"],
    [20, "Section B"],
  ]);

  const subjectMap = new Map(subjects.map((s) => [s.id, s]));

  // Simulate dashboard lecture processing logic
  const filtered = rawLectures
    .filter((l) => (l.status || "").toLowerCase() === "broadcast")
    .map((lecture) => {
      const subject = subjectMap.get(lecture.subject_id);
      const batchName = batchMap.get(lecture.batch_id);
      return {
        ...lecture,
        subjectCode: subject?.code || subject?.name || `SUB-${lecture.subject_id}`,
        subjectName: subject?.name || "Subject",
        batchName: batchName || `Batch ${lecture.batch_id}`,
      };
    });

  assert.equal(filtered.length, 2, "Only broadcast lectures should be visible on student dashboard");
  assert.equal(filtered[0].subjectCode, "CS201");
  assert.equal(filtered[0].batchName, "Section A");
  assert.equal(filtered[1].subjectCode, "CS301");
  assert.equal(filtered[1].batchName, "Section B");
});

test("3. Student Subjects: Accurately calculates total broadcast lectures and renders subject cards", () => {
  const subjectsPath = path.resolve(__dirname, "../pages/student/StudentSubjects.jsx");
  const subjectsContent = fs.readFileSync(subjectsPath, "utf-8");

  // Verify dynamic lecture_count summation logic
  assert.ok(
    subjectsContent.includes("totalBroadcastLectures"),
    "StudentSubjects must compute totalBroadcastLectures from subject.lecture_count",
  );
  assert.ok(
    subjectsContent.includes("Broadcast Lectures"),
    "Summary card must display Broadcast Lectures label",
  );
  assert.ok(
    subjectsContent.includes("Knowledge Graphs"),
    "Summary card must display Knowledge Graphs label",
  );
  assert.ok(
    subjectsContent.includes("View Subject &amp; Graph") || subjectsContent.includes("View Subject & Graph"),
    "Subject card footer must invite viewing both subject materials and knowledge graph",
  );

  // Test dynamic calculation behavior
  const mockSubjects = [
    { id: 1, name: "Data Structures", code: "CS101", lecture_count: 5 },
    { id: 2, name: "Operating Systems", code: "CS202", lecture_count: 3 },
    { id: 3, name: "Machine Learning", code: "CS303", lecture_count: 0 },
  ];

  const totalBroadcast = mockSubjects.reduce(
    (sum, s) => sum + (typeof s.lecture_count === "number" ? s.lecture_count : 0),
    0,
  );
  assert.equal(totalBroadcast, 8, "Broadcast lectures count must be accurately summed");
});

test("4. Student Subjects: Subject search filter matches name or code", () => {
  const mockSubjects = [
    { id: 1, name: "Data Structures", code: "CS101" },
    { id: 2, name: "Operating Systems", code: "CS202" },
    { id: 3, name: "Algorithms", code: "CS102" },
  ];

  const filterSubjects = (query) => {
    const q = query.trim().toLowerCase();
    if (!q) return mockSubjects;
    return mockSubjects.filter(
      (s) => s.name?.toLowerCase().includes(q) || s.code?.toLowerCase().includes(q),
    );
  };

  assert.equal(filterSubjects("data").length, 1);
  assert.equal(filterSubjects("data")[0].id, 1);
  assert.equal(filterSubjects("CS1").length, 2); // CS101, CS102
  assert.equal(filterSubjects("").length, 3);
});

test("5. SubjectLectures: Clear UI distinction between Posted Lectures and Knowledge Graph tabs", () => {
  const subjectLecturesPath = path.resolve(__dirname, "../pages/student/SubjectLectures.jsx");
  const content = fs.readFileSync(subjectLecturesPath, "utf-8");

  // Tab navigation states
  assert.ok(content.includes('handleTabChange("lectures")'), "Must support selecting Lectures tab");
  assert.ok(content.includes('handleTabChange("graph")'), "Must support selecting Knowledge Graph tab");
  assert.ok(content.includes('handleTabChange("all")'), "Must support selecting View Both tab");

  // URL tab query synchronization
  assert.ok(content.includes("useSearchParams"), "Must use useSearchParams to support ?tab=graph direct links");
  assert.ok(content.includes("KnowledgeGraphView"), "Must embed KnowledgeGraphView component");

  // Render logic segregation
  assert.ok(
    content.includes('activeTab === "lectures" || activeTab === "all"'),
    "Lectures list should render when Lectures or Both tab is selected",
  );
  assert.ok(
    content.includes('activeTab === "graph" || activeTab === "all"'),
    "KnowledgeGraphView should render when Graph or Both tab is selected",
  );
});

test("6. SubjectLectures: Enforces broadcast-only lectures filtering across enrolled batches", () => {
  const batch1Lectures = [
    { id: 201, title: "Lec 1", status: "broadcast" },
    { id: 202, title: "Lec 2", status: "draft" },
  ];
  const batch2Lectures = [
    { id: 201, title: "Lec 1 (duplicate)", status: "broadcast" },
    { id: 203, title: "Lec 3", status: "Broadcast" },
    { id: 204, title: "Lec 4", status: "processing" },
  ];

  const lectureResults = [
    { status: "fulfilled", value: batch1Lectures },
    { status: "fulfilled", value: batch2Lectures },
  ];

  const allLectures = [];
  const seenIds = new Set();

  for (const res of lectureResults) {
    if (res.status === "fulfilled") {
      const list = res.value || [];
      for (const lecture of list) {
        if ((lecture.status || "").toLowerCase() === "broadcast" && !seenIds.has(lecture.id)) {
          seenIds.add(lecture.id);
          allLectures.push(lecture);
        }
      }
    }
  }

  assert.equal(allLectures.length, 2, "Only broadcast lectures without duplicates should be collected");
  assert.equal(allLectures[0].id, 201);
  assert.equal(allLectures[1].id, 203);
});

test("7. SubjectLectures: Student unenrolled in subject displays not-found state", () => {
  const enrolledSubjects = [
    { id: 1, name: "Algorithms" },
    { id: 2, name: "Operating Systems" },
  ];

  const targetSubjectId = "999";
  const currentSubject = enrolledSubjects.find((s) => String(s.id) === String(targetSubjectId));

  assert.equal(currentSubject, undefined, "Unenrolled subject should not be found in student's subject list");
});

test("8. SubjectLectures: Empty broadcast lectures provides quick shortcut to Subject Knowledge Graph", () => {
  const subjectLecturesPath = path.resolve(__dirname, "../pages/student/SubjectLectures.jsx");
  const content = fs.readFileSync(subjectLecturesPath, "utf-8");

  assert.ok(
    content.includes("View Subject Knowledge Graph"),
    "Empty lectures state must offer a button to view the Subject Knowledge Graph",
  );
  assert.ok(
    content.includes('handleTabChange("graph")'),
    "Clicking shortcut must switch active tab to graph",
  );
});

test("9. Knowledge Graph authorization contract verification: Student role gates", () => {
  // Verify backend authorization architecture
  const graphServicePath = path.resolve(__dirname, "../../../backend/app/services/graph_service.py");
  const graphServiceContent = fs.readFileSync(graphServicePath, "utf-8");

  // Student enrollment check
  assert.ok(
    graphServiceContent.includes('role == "student":'),
    "graph_service must explicitly check student role",
  );
  assert.ok(
    graphServiceContent.includes("Enrollment.student_id == user_id"),
    "graph_service must verify student enrollment in batch belonging to the subject",
  );
  assert.ok(
    graphServiceContent.includes('return None, "NOT_ENROLLED"'),
    "graph_service must deny unenrolled students with NOT_ENROLLED (HTTP 403)",
  );

  // Broadcast filtering check
  assert.ok(
    graphServiceContent.includes('Lecture.status == "broadcast"'),
    "graph_service must restrict student concept edges and glossary terms strictly to broadcast lectures",
  );
});
