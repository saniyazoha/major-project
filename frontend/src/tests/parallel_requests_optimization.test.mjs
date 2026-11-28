import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

/**
 * Controller modeling StudentDashboard data loading & concurrency logic
 * Exactly mirroring StudentDashboard.jsx
 */
class StudentDashboardController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.subjects = [];
    this.lectures = [];
    this.quizStats = null;
    this.loading = true;
    this.error = null;
    this.isMounted = true;
  }

  async fetchDashboardData() {
    this.loading = true;
    this.error = null;

    try {
      // 1. Fetch independent subjects, broadcast lectures, and quiz stats concurrently
      const [subjectsRes, lecturesRes, quizStatsRes] = await Promise.allSettled([
        this.apiClient.get("/subjects"),
        this.apiClient.get("/lectures"),
        this.apiClient.get("/students/quiz-stats"),
      ]);

      if (!this.isMounted) return;

      if (quizStatsRes.status === "fulfilled") {
        this.quizStats = quizStatsRes.value;
      } else {
        this.quizStats = null;
      }

      let subjectsList = [];
      if (subjectsRes.status === "fulfilled") {
        subjectsList = Array.isArray(subjectsRes.value)
          ? subjectsRes.value
          : subjectsRes.value?.data || [];
        this.subjects = subjectsList;
      } else {
        this.subjects = [];
      }

      const subjectMap = new Map(subjectsList.map((s) => [s.id, s]));

      // 2. Fetch enrolled batches concurrently for each subject in parallel
      const batchMap = new Map();
      if (subjectsList.length > 0) {
        const batchResults = await Promise.allSettled(
          subjectsList.map((s) => this.apiClient.get(`/subjects/${s.id}/batches`))
        );

        if (!this.isMounted) return;

        for (const res of batchResults) {
          if (res.status === "fulfilled") {
            const batchesList = Array.isArray(res.value)
              ? res.value
              : res.value?.data || [];
            for (const b of batchesList) {
              batchMap.set(b.id, b.batchname || b.name || `Batch ${b.id}`);
            }
          }
        }
      }

      // 3. Process broadcast lectures without redundant per-batch requests
      if (lecturesRes.status === "fulfilled") {
        const rawLectures = Array.isArray(lecturesRes.value)
          ? lecturesRes.value
          : lecturesRes.value?.data || [];

        const allLectures = rawLectures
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
          })
          .sort(
            (a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0),
          );

        this.lectures = allLectures;
      } else {
        this.lectures = [];
        if (subjectsRes.status === "rejected") {
          this.error =
            lecturesRes.reason?.message ||
            subjectsRes.reason?.message ||
            "Failed to load dashboard data. Please try again.";
        } else {
          this.error =
            lecturesRes.reason?.message ||
            "Failed to load lectures. Please try again.";
        }
      }
    } catch (err) {
      if (this.isMounted) {
        this.error = err.message || "Failed to load dashboard data. Please try again.";
      }
    } finally {
      if (this.isMounted) {
        this.loading = false;
      }
    }
  }
}

/**
 * Controller modeling SubjectLectures data loading & concurrency logic
 * Exactly mirroring SubjectLectures.jsx
 */
class SubjectLecturesController {
  constructor(apiClientMock, subjectId) {
    this.apiClient = apiClientMock;
    this.subjectId = subjectId;
    this.subject = null;
    this.batches = [];
    this.lectures = [];
    this.loading = true;
    this.error = null;
    this.isMounted = true;
  }

  async fetchData() {
    this.loading = true;
    this.error = null;

    try {
      // 1. Fetch subjects list and enrolled batches concurrently
      const [subjectsRes, batchesRes] = await Promise.allSettled([
        this.apiClient.get("/subjects"),
        this.apiClient.get(`/subjects/${this.subjectId}/batches`),
      ]);

      if (!this.isMounted) return;

      let currentSubject = null;
      if (subjectsRes.status === "fulfilled") {
        const subjectsList = Array.isArray(subjectsRes.value)
          ? subjectsRes.value
          : subjectsRes.value?.data || [];
        currentSubject = subjectsList.find(
          (s) => String(s.id) === String(this.subjectId),
        );
        this.subject = currentSubject || null;
      } else {
        this.subject = null;
      }

      let enrolledBatches = [];
      if (batchesRes.status === "fulfilled") {
        enrolledBatches = Array.isArray(batchesRes.value)
          ? batchesRes.value
          : batchesRes.value?.data || [];
        this.batches = enrolledBatches;
      } else {
        this.batches = [];
      }

      if (subjectsRes.status === "rejected" && batchesRes.status === "rejected") {
        this.error =
          batchesRes.reason?.message ||
          subjectsRes.reason?.message ||
          "Failed to load subject details. Please try again.";
        this.loading = false;
        return;
      }

      if (subjectsRes.status === "fulfilled" && !currentSubject) {
        this.lectures = [];
        this.loading = false;
        return;
      }

      if (enrolledBatches.length === 0) {
        this.lectures = [];
        this.loading = false;
        return;
      }

      // 2. Fetch lectures for each enrolled batch concurrently
      const lectureResults = await Promise.allSettled(
        enrolledBatches.map((b) => this.apiClient.get(`/lectures?batch_id=${b.id}`)),
      );

      if (!this.isMounted) return;

      const allLectures = [];
      const seenIds = new Set();
      let hasAnySuccess = false;

      for (const res of lectureResults) {
        if (res.status === "fulfilled") {
          hasAnySuccess = true;
          const batchLectures = Array.isArray(res.value)
            ? res.value
            : res.value?.data || [];
          for (const lecture of batchLectures) {
            if (
              (lecture.status || "").toLowerCase() === "broadcast" &&
              !seenIds.has(lecture.id)
            ) {
              seenIds.add(lecture.id);
              allLectures.push(lecture);
            }
          }
        }
      }

      if (!hasAnySuccess && lectureResults.length > 0) {
        const firstError = lectureResults.find((r) => r.status === "rejected")?.reason;
        this.error = firstError?.message || "Failed to load lectures. Please try again.";
      }

      this.lectures = allLectures;
    } catch (err) {
      if (this.isMounted) {
        this.error = err.message || "Failed to load lectures. Please try again.";
      }
    } finally {
      if (this.isMounted) {
        this.loading = false;
      }
    }
  }
}

/**
 * Controller modeling FacultyLectureDetails material loading concurrency logic
 */
class FacultyLecturePackageController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.notes = "";
    this.notesLoading = false;
    this.notesError = null;

    this.flashcards = [];
    this.flashcardsLoading = false;
    this.flashcardsError = null;

    this.quizQuestions = [];
    this.quizzesLoading = false;
    this.quizzesError = null;

    this.glossaryItems = [];
    this.glossaryLoading = false;
    this.glossaryError = null;

    this.currentLectureId = null;
    this.packageRequestId = 0;
  }

  async fetchGeneratedPackage(lecId) {
    const reqId = ++this.packageRequestId;
    this.currentLectureId = lecId;

    this.notesLoading = true;
    this.notesError = null;
    this.flashcardsLoading = true;
    this.flashcardsError = null;
    this.quizzesLoading = true;
    this.quizzesError = null;
    this.glossaryLoading = true;
    this.glossaryError = null;

    const fetchNotes = async () => {
      try {
        const data = await this.apiClient.get(`/lectures/${lecId}/notes`);
        if (reqId === this.packageRequestId) {
          this.notes = data.markdown_content || "";
        }
      } catch (err) {
        if (reqId === this.packageRequestId && err.status !== 404) {
          this.notesError = err.message;
        }
      } finally {
        if (reqId === this.packageRequestId) this.notesLoading = false;
      }
    };

    const fetchFlashcards = async () => {
      try {
        const data = await this.apiClient.get(`/lectures/${lecId}/flashcards`);
        if (reqId === this.packageRequestId) {
          this.flashcards = data || [];
        }
      } catch (err) {
        if (reqId === this.packageRequestId && err.status !== 404) {
          this.flashcardsError = err.message;
        }
      } finally {
        if (reqId === this.packageRequestId) this.flashcardsLoading = false;
      }
    };

    const fetchQuizzes = async () => {
      try {
        const data = await this.apiClient.get(`/lectures/${lecId}/quizzes`);
        if (reqId === this.packageRequestId) {
          this.quizQuestions = data || [];
        }
      } catch (err) {
        if (reqId === this.packageRequestId && err.status !== 404) {
          this.quizzesError = err.message;
        }
      } finally {
        if (reqId === this.packageRequestId) this.quizzesLoading = false;
      }
    };

    const fetchGlossary = async () => {
      try {
        const data = await this.apiClient.get(`/lectures/${lecId}/glossary`);
        if (reqId === this.packageRequestId) {
          this.glossaryItems = data || [];
        }
      } catch (err) {
        if (reqId === this.packageRequestId && err.status !== 404) {
          this.glossaryError = err.message;
        }
      } finally {
        if (reqId === this.packageRequestId) this.glossaryLoading = false;
      }
    };

    await Promise.allSettled([
      fetchNotes(),
      fetchFlashcards(),
      fetchQuizzes(),
      fetchGlossary(),
    ]);
  }
}

// ----------------- TEST SUITE -----------------

test("1. Student dashboard independent requests (/subjects, /lectures, /quiz-stats) execute concurrently", async () => {
  const requestHistory = [];
  let pendingCountAtPeak = 0;
  let currentActive = 0;

  const mockApi = {
    get: async (url) => {
      currentActive++;
      if (currentActive > pendingCountAtPeak) {
        pendingCountAtPeak = currentActive;
      }
      requestHistory.push({ url, event: "start" });

      await new Promise((r) => setTimeout(r, 10));

      currentActive--;
      requestHistory.push({ url, event: "end" });

      if (url === "/subjects") return [{ id: 1, name: "OS" }];
      if (url === "/lectures") return [{ id: 10, title: "Lec 1", subject_id: 1, batch_id: 1, status: "broadcast" }];
      if (url === "/students/quiz-stats") return { average_score: 90 };
      if (url === "/subjects/1/batches") return [{ id: 1, batchname: "Batch A" }];
      return [];
    },
  };

  const controller = new StudentDashboardController(mockApi);
  await controller.fetchDashboardData();

  // The first three requests must be /subjects, /lectures, /students/quiz-stats
  const initialStarts = requestHistory.slice(0, 3).map((r) => r.url);
  assert.ok(initialStarts.includes("/subjects"));
  assert.ok(initialStarts.includes("/lectures"));
  assert.ok(initialStarts.includes("/students/quiz-stats"));

  // Concurrency check: multiple requests were in-flight simultaneously
  assert.ok(pendingCountAtPeak >= 3, `Expected at least 3 concurrent requests, got ${pendingCountAtPeak}`);
});

test("2. Dashboard does NOT fetch lectures separately for each batch (single /lectures query)", async () => {
  const calledUrls = [];

  const mockApi = {
    get: async (url) => {
      calledUrls.push(url);
      if (url === "/subjects") {
        return [
          { id: 1, name: "Distributed Systems" },
          { id: 2, name: "Computer Networks" },
        ];
      }
      if (url === "/subjects/1/batches") return [{ id: 101, batchname: "DS-A" }, { id: 102, batchname: "DS-B" }];
      if (url === "/subjects/2/batches") return [{ id: 201, batchname: "CN-A" }, { id: 202, batchname: "CN-B" }];
      if (url === "/lectures") {
        return [
          { id: 1, title: "Lec 1", subject_id: 1, batch_id: 101, status: "broadcast" },
          { id: 2, title: "Lec 2", subject_id: 2, batch_id: 201, status: "broadcast" },
        ];
      }
      if (url === "/students/quiz-stats") return null;
      return [];
    },
  };

  const controller = new StudentDashboardController(mockApi);
  await controller.fetchDashboardData();

  // Must have called /lectures exactly once
  const lectureCalls = calledUrls.filter((u) => u === "/lectures");
  assert.equal(lectureCalls.length, 1, "Should call /lectures exactly once");

  // Must NOT have called per-batch lecture queries
  const perBatchCalls = calledUrls.filter((u) => u.startsWith("/lectures?batch_id="));
  assert.equal(perBatchCalls.length, 0, "Should NOT call /lectures?batch_id= for batches");

  // Batch names properly populated
  assert.equal(controller.lectures[0].batchName, "DS-A");
  assert.equal(controller.lectures[1].batchName, "CN-A");
});

test("3. Student dashboard preserves lecture filtering (broadcast-only) and sorting", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "Algorithms", code: "CS201" }];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "Sec-1" }];
      if (url === "/lectures") {
        return [
          { id: 1, title: "Old Broadcast", status: "broadcast", subject_id: 1, batch_id: 10, created_at: "2026-01-01T10:00:00Z" },
          { id: 2, title: "Draft Lecture", status: "draft", subject_id: 1, batch_id: 10, created_at: "2026-02-01T10:00:00Z" },
          { id: 3, title: "Uploaded Lecture", status: "uploaded", subject_id: 1, batch_id: 10, created_at: "2026-03-01T10:00:00Z" },
          { id: 4, title: "New Broadcast", status: "broadcast", subject_id: 1, batch_id: 10, created_at: "2026-04-01T10:00:00Z" },
        ];
      }
      if (url === "/students/quiz-stats") return null;
    },
  };

  const controller = new StudentDashboardController(mockApi);
  await controller.fetchDashboardData();

  assert.equal(controller.lectures.length, 2, "Only broadcast lectures should be visible");
  assert.equal(controller.lectures[0].title, "New Broadcast");
  assert.equal(controller.lectures[1].title, "Old Broadcast");
  assert.equal(controller.lectures[0].subjectCode, "CS201");
  assert.equal(controller.lectures[0].batchName, "Sec-1");
});

test("4. SubjectLectures: Subject and batch requests execute concurrently", async () => {
  const startOrder = [];
  let peakActive = 0;
  let active = 0;

  const mockApi = {
    get: async (url) => {
      active++;
      if (active > peakActive) peakActive = active;
      startOrder.push(url);
      await new Promise((r) => setTimeout(r, 10));
      active--;

      if (url === "/subjects") return [{ id: 5, name: "Databases" }];
      if (url === "/subjects/5/batches") return [{ id: 501, batchname: "DB-1" }];
      if (url === "/lectures?batch_id=501") return [{ id: 1, title: "SQL Basics", status: "broadcast" }];
      return [];
    },
  };

  const controller = new SubjectLecturesController(mockApi, 5);
  await controller.fetchData();

  assert.ok(startOrder.includes("/subjects"));
  assert.ok(startOrder.includes("/subjects/5/batches"));
  assert.ok(peakActive >= 2, "Subject and batches should be requested concurrently");
  assert.equal(controller.lectures.length, 1);
  assert.equal(controller.lectures[0].title, "SQL Basics");
});

test("5. SubjectLectures: Multiple batch lecture requests execute concurrently where required", async () => {
  let batchLecturePeak = 0;
  let batchLectureActive = 0;

  const mockApi = {
    get: async (url) => {
      if (url.startsWith("/lectures?batch_id=")) {
        batchLectureActive++;
        if (batchLectureActive > batchLecturePeak) batchLecturePeak = batchLectureActive;
        await new Promise((r) => setTimeout(r, 10));
        batchLectureActive--;
        return [{ id: Math.random(), title: "Batch Lec", status: "broadcast" }];
      }
      if (url === "/subjects") return [{ id: 9, name: "Cloud Computing" }];
      if (url === "/subjects/9/batches") return [{ id: 901 }, { id: 902 }, { id: 903 }];
      return [];
    },
  };

  const controller = new SubjectLecturesController(mockApi, 9);
  await controller.fetchData();

  assert.equal(batchLecturePeak, 3, "All 3 batch lecture requests should be executed concurrently");
  assert.equal(controller.lectures.length, 3);
});

test("6. Resilience: One failed request does not break unrelated successful data", async () => {
  // A. In SubjectLectures: Batch 101 succeeds, Batch 102 fails (500)
  const mockApiSubject = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "Math" }];
      if (url === "/subjects/1/batches") return [{ id: 101 }, { id: 102 }];
      if (url === "/lectures?batch_id=101") return [{ id: 55, title: "Calculus", status: "broadcast" }];
      if (url === "/lectures?batch_id=102") throw new Error("Batch 102 500 error");
      return [];
    },
  };

  const subjController = new SubjectLecturesController(mockApiSubject, 1);
  await subjController.fetchData();

  // Batch 101 lectures preserved despite Batch 102 error
  assert.equal(subjController.lectures.length, 1);
  assert.equal(subjController.lectures[0].title, "Calculus");

  // B. In StudentDashboard: /students/quiz-stats fails, but subjects & lectures load normally
  const mockApiDashboard = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "Physics" }];
      if (url === "/lectures") return [{ id: 2, title: "Mechanics", status: "broadcast", subject_id: 1, batch_id: 5 }];
      if (url === "/students/quiz-stats") throw new Error("Quiz stats error");
      if (url === "/subjects/1/batches") return [{ id: 5, batchname: "Phys-A" }];
    },
  };

  const dashController = new StudentDashboardController(mockApiDashboard);
  await dashController.fetchDashboardData();

  assert.equal(dashController.error, null);
  assert.equal(dashController.quizStats, null);
  assert.equal(dashController.lectures.length, 1);
  assert.equal(dashController.lectures[0].title, "Mechanics");
  assert.equal(dashController.lectures[0].batchName, "Phys-A");
});

test("7. Faculty material requests execute concurrently with independent error isolation", async () => {
  let materialsPeak = 0;
  let materialsActive = 0;

  const mockApi = {
    get: async (url) => {
      materialsActive++;
      if (materialsActive > materialsPeak) materialsPeak = materialsActive;
      await new Promise((r) => setTimeout(r, 10));
      materialsActive--;

      if (url.endsWith("/notes")) return { markdown_content: "# Notes content" };
      if (url.endsWith("/flashcards")) throw new Error("Flashcards backend error");
      if (url.endsWith("/quizzes")) return [{ id: 1, question: "Q1" }];
      if (url.endsWith("/glossary")) return [{ id: 1, term: "API" }];
      return {};
    },
  };

  const controller = new FacultyLecturePackageController(mockApi);
  await controller.fetchGeneratedPackage(42);

  // All 4 were in-flight together
  assert.equal(materialsPeak, 4, "All 4 material types should be fetched concurrently");

  // Notes, Quizzes, Glossary loaded successfully
  assert.equal(controller.notes, "# Notes content");
  assert.equal(controller.notesLoading, false);
  assert.equal(controller.notesError, null);

  assert.equal(controller.quizQuestions.length, 1);
  assert.equal(controller.quizzesLoading, false);
  assert.equal(controller.quizzesError, null);

  assert.equal(controller.glossaryItems.length, 1);
  assert.equal(controller.glossaryLoading, false);
  assert.equal(controller.glossaryError, null);

  // Flashcards failed, with error recorded without affecting others
  assert.equal(controller.flashcards.length, 0);
  assert.equal(controller.flashcardsLoading, false);
  assert.equal(controller.flashcardsError, "Flashcards backend error");
});

test("8. Stale responses cannot overwrite the currently selected lecture", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/1/notes") {
        // Slow response for lecture 1
        await new Promise((r) => setTimeout(r, 50));
        return { markdown_content: "Old lecture 1 notes" };
      }
      if (url === "/lectures/2/notes") {
        // Fast response for lecture 2
        await new Promise((r) => setTimeout(r, 10));
        return { markdown_content: "New lecture 2 notes" };
      }
      return {};
    },
  };

  const controller = new FacultyLecturePackageController(mockApi);

  // User opens Lecture 1
  const p1 = controller.fetchGeneratedPackage(1);

  // User quickly switches to Lecture 2
  const p2 = controller.fetchGeneratedPackage(2);

  await Promise.all([p1, p2]);

  // Notes must be for Lecture 2, not overwritten by the late Lecture 1 response
  assert.equal(controller.notes, "New lecture 2 notes");
});

test("9. Static verification: Concurrency patterns enforced in source files", () => {
  const dashPath = path.resolve(__dirname, "../pages/student/StudentDashboard.jsx");
  const dashContent = fs.readFileSync(dashPath, "utf-8");

  // StudentDashboard uses Promise.allSettled for concurrent fetching
  assert.ok(dashContent.includes("Promise.allSettled"), "StudentDashboard should use Promise.allSettled");

  // StudentDashboard should NOT have waterfall query /lectures?batch_id=
  assert.ok(
    !dashContent.includes("/lectures?batch_id="),
    "StudentDashboard should not fetch lectures per-batch"
  );

  const subjPath = path.resolve(__dirname, "../pages/student/SubjectLectures.jsx");
  const subjContent = fs.readFileSync(subjPath, "utf-8");

  // SubjectLectures uses Promise.allSettled for concurrent fetching
  assert.ok(subjContent.includes("Promise.allSettled"), "SubjectLectures should use Promise.allSettled");

  const facPath = path.resolve(__dirname, "../pages/faculty/FacultyLectureDetails.jsx");
  const facContent = fs.readFileSync(facPath, "utf-8");

  // FacultyLectureDetails uses Promise.allSettled for concurrent material fetching
  assert.ok(facContent.includes("Promise.allSettled"), "FacultyLectureDetails should use Promise.allSettled");
});

