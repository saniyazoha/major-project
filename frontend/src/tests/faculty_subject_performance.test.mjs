import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

/**
 * Controller modeling FacultySubjects data loading & subject creation
 * Exactly mirrors FacultySubjects.jsx
 */
class FacultySubjectsController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.realSubjects = [];
    this.isLoading = true;
    this.isLoaded = false;
    this.formError = null;
    this.pageSuccessMsg = null;
    this.isModalOpen = false;
    this.newSubjectName = "";
  }

  async fetchSubjectsData() {
    this.isLoading = true;
    try {
      const fetchedSubjects = await this.apiClient.get("/subjects").catch(() => []);
      if (Array.isArray(fetchedSubjects)) {
        this.realSubjects = fetchedSubjects;
      }
      this.isLoaded = true;
    } finally {
      this.isLoading = false;
    }
  }

  get subjectsWithLectures() {
    if (!this.isLoaded) return [];
    return this.realSubjects.map((subject) => ({
      id: subject.id,
      name: subject.name,
      code: `SUB-${subject.id}`,
      description: `${subject.name} course subject`,
      lectureCount: subject.lecture_count ?? 0,
    }));
  }

  async handleCreateSubject(nameInput) {
    const trimmed = (nameInput || "").trim();
    if (!trimmed) {
      this.formError = "Subject name cannot be empty.";
      return false;
    }

    try {
      this.formError = null;
      const res = await this.apiClient.post("/subjects", { name: trimmed });
      this.pageSuccessMsg = `Subject "${res?.name || trimmed}" created successfully!`;
      this.newSubjectName = "";
      this.isModalOpen = false;
      await this.fetchSubjectsData();
      return true;
    } catch (err) {
      this.formError = err?.message || "Failed to create subject.";
      return false;
    }
  }
}

/**
 * Controller modeling FacultySubjectDetails data loading, roster decoupling, & batch creation
 * Exactly mirrors FacultySubjectDetails.jsx
 */
class FacultySubjectDetailsController {
  constructor(apiClientMock, subjectId) {
    this.apiClient = apiClientMock;
    this.subjectId = subjectId;
    this.realSubject = null;
    this.realLectures = [];
    this.realBatches = [];
    this.isLoading = true;

    // Roster decoupled states
    this.batchStudentsMap = {};
    this.isRosterLoading = false;
    this.rosterErrorMap = {};
    this.rosterSubjectId = subjectId;
    this.isMounted = true;

    // Batch creation
    this.isBatchModalOpen = false;
    this.newBatchName = "";
    this.batchFormError = null;
    this.batchPageSuccessMsg = null;
  }

  async loadData(subjId = this.subjectId) {
    this.isLoading = true;
    const currentSubjectId = subjId;
    this.rosterSubjectId = currentSubjectId;
    this.batchStudentsMap = {};
    this.rosterErrorMap = {};
    this.isRosterLoading = true;

    try {
      const [fetchedSubjects, fetchedLectures, fetchedBatches] = await Promise.all([
        this.apiClient.get("/subjects").catch(() => []),
        this.apiClient.get(`/lectures?subject_id=${currentSubjectId}`).catch(() => []),
        this.apiClient.get(`/subjects/${currentSubjectId}/batches`).catch(() => []),
      ]);

      if (this.isMounted && this.rosterSubjectId === currentSubjectId) {
        if (Array.isArray(fetchedSubjects)) {
          const found = fetchedSubjects.find((item) => String(item.id) === String(currentSubjectId));
          if (found) this.realSubject = found;
        }
        if (Array.isArray(fetchedLectures)) {
          this.realLectures = fetchedLectures;
        }
        if (Array.isArray(fetchedBatches)) {
          this.realBatches = fetchedBatches;
          // Trigger roster asynchronously in background without awaiting before clearing isLoading
          this.fetchStudentsForBatches(fetchedBatches, currentSubjectId);
        }
      }
    } finally {
      if (this.isMounted && this.rosterSubjectId === currentSubjectId) {
        this.isLoading = false;
      }
    }
  }

  async fetchStudentsForBatches(batchesList, targetSubjectId) {
    if (!Array.isArray(batchesList) || batchesList.length === 0) {
      this.batchStudentsMap = {};
      this.isRosterLoading = false;
      return;
    }

    try {
      this.isRosterLoading = true;
      const studentPromises = batchesList.map((batch) =>
        this.apiClient
          .get(`/batches/${batch.id}/students`)
          .then((res) => ({ batchId: batch.id, students: Array.isArray(res) ? res : [], error: false }))
          .catch(() => ({ batchId: batch.id, students: null, error: true }))
      );

      const results = await Promise.all(studentPromises);

      if (!this.isMounted || this.rosterSubjectId !== targetSubjectId) {
        return;
      }

      const map = {};
      const errMap = {};
      results.forEach(({ batchId, students, error }) => {
        if (error) {
          errMap[batchId] = true;
        } else {
          map[batchId] = students;
        }
      });

      this.batchStudentsMap = { ...this.batchStudentsMap, ...map };
      this.rosterErrorMap = { ...this.rosterErrorMap, ...errMap };
    } finally {
      if (this.isMounted && this.rosterSubjectId === targetSubjectId) {
        this.isRosterLoading = false;
      }
    }
  }

  getBatchStudentCountText(batchId) {
    const students = this.batchStudentsMap[batchId];
    const isPending = students === undefined && !this.rosterErrorMap[batchId];
    const isFailed = Boolean(this.rosterErrorMap[batchId]);

    if (isPending) return "...";
    if (isFailed) return "—";
    const count = students?.length ?? 0;
    return `${count} ${count === 1 ? "student" : "students"}`;
  }

  async handleCreateBatch(nameInput) {
    const trimmed = (nameInput || "").trim();
    if (!trimmed) {
      this.batchFormError = "Batch name cannot be empty.";
      return false;
    }

    try {
      this.batchFormError = null;
      const res = await this.apiClient.post(`/subjects/${this.subjectId}/batches`, {
        batchname: trimmed,
      });

      this.batchPageSuccessMsg = `Batch "${res?.batchname || trimmed}" created successfully!`;
      this.newBatchName = "";
      this.isBatchModalOpen = false;

      // Refresh batches
      const fetched = await this.apiClient.get(`/subjects/${this.subjectId}/batches`);
      if (Array.isArray(fetched)) {
        this.realBatches = fetched;
        this.fetchStudentsForBatches(fetched, this.subjectId);
      }
      return true;
    } catch (err) {
      this.batchFormError = err?.message || "Failed to create batch.";
      return false;
    }
  }
}

// ----------------- TEST SUITE -----------------

test("1. FacultySubjects does NOT fetch /lectures and uses subject.lecture_count", async () => {
  const calledUrls = [];
  const mockApi = {
    get: async (url) => {
      calledUrls.push(url);
      if (url === "/subjects") {
        return [
          { id: 1, name: "OS", lecture_count: 5 },
          { id: 2, name: "Algorithms", lecture_count: 3 },
        ];
      }
      return [];
    },
  };

  const controller = new FacultySubjectsController(mockApi);
  await controller.fetchSubjectsData();

  assert.equal(calledUrls.length, 1);
  assert.equal(calledUrls[0], "/subjects");
  assert.ok(!calledUrls.includes("/lectures"), "Should not call /lectures on subjects list");

  const cards = controller.subjectsWithLectures;
  assert.equal(cards.length, 2);
  assert.equal(cards[0].lectureCount, 5);
  assert.equal(cards[1].lectureCount, 3);
});

test("2. FacultySubjectDetails passes subject_id filter to avoid fetching unrelated lectures", async () => {
  const calledUrls = [];
  const mockApi = {
    get: async (url) => {
      calledUrls.push(url);
      if (url === "/subjects") return [{ id: 42, name: "Computer Networks" }];
      if (url === "/lectures?subject_id=42") return [{ id: 101, title: "Lec 1", subject_id: 42 }];
      if (url === "/subjects/42/batches") return [{ id: 5, batchname: "Batch-1" }];
      if (url === "/batches/5/students") return [];
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 42);
  await controller.loadData();

  assert.ok(
    calledUrls.includes("/lectures?subject_id=42"),
    "Must fetch subject-filtered lectures"
  );
  assert.ok(
    !calledUrls.includes("/lectures"),
    "Must NOT fetch all unfiltered lectures"
  );
  assert.equal(controller.realLectures.length, 1);
});

test("3. Main subject details render without waiting for student roster requests", async () => {
  let rosterResolved = false;
  let pageLoadedBeforeRoster = false;

  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "OS" }];
      if (url.startsWith("/lectures?subject_id=")) return [];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "Batch-A" }];
      if (url === "/batches/10/students") {
        // Slow roster request
        await new Promise((r) => setTimeout(r, 60));
        rosterResolved = true;
        return [{ id: 1, name: "Student 1" }];
      }
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  const loadPromise = controller.loadData();

  await loadPromise;

  // Main page is no longer loading even though roster is still in-flight
  pageLoadedBeforeRoster = !controller.isLoading && !rosterResolved;
  assert.equal(pageLoadedBeforeRoster, true, "Main page must render before slow roster request completes");
  assert.equal(controller.realSubject.name, "OS");
  assert.equal(controller.realBatches.length, 1);

  // Wait for background roster to finish
  await new Promise((r) => setTimeout(r, 80));
  assert.equal(controller.getBatchStudentCountText(10), "1 student");
});

test("4. Pending roster counts do NOT appear as zero (displays '...' placeholder)", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "OS" }];
      if (url.startsWith("/lectures?subject_id=")) return [];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "Batch-A" }, { id: 20, batchname: "Batch-B" }];
      if (url.startsWith("/batches/")) {
        // Pending
        return new Promise(() => {});
      }
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  await controller.loadData();

  // Page is loaded, but roster counts are pending
  assert.equal(controller.isLoading, false);
  assert.equal(controller.getBatchStudentCountText(10), "...", "Must show '...' not '0 students'");
  assert.equal(controller.getBatchStudentCountText(20), "...", "Must show '...' not '0 students'");
});

test("5. Genuine zero enrolled students displays '0 students' once loaded", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "OS" }];
      if (url.startsWith("/lectures?subject_id=")) return [];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "Batch-A" }];
      if (url === "/batches/10/students") return []; // empty array = genuine 0 students
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  await controller.loadData();
  await new Promise((r) => setTimeout(r, 10));

  assert.equal(controller.getBatchStudentCountText(10), "0 students");
});

test("6. Partial roster failure displays '—' for failed batch while successful batch displays count", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "OS" }];
      if (url.startsWith("/lectures?subject_id=")) return [];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "Batch-A" }, { id: 20, batchname: "Batch-B" }];
      if (url === "/batches/10/students") return [{ id: 1 }, { id: 2 }, { id: 3 }];
      if (url === "/batches/20/students") throw new Error("Roster DB error");
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  await controller.loadData();
  await new Promise((r) => setTimeout(r, 10));

  // Successful batch shows count
  assert.equal(controller.getBatchStudentCountText(10), "3 students");
  // Failed batch shows fallback placeholder
  assert.equal(controller.getBatchStudentCountText(20), "—");
  // Page remains loaded and functional
  assert.equal(controller.isLoading, false);
});

test("7. Stale roster responses cannot overwrite data when switching subjects", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/subjects") return [{ id: 1, name: "OS" }, { id: 2, name: "DB" }];
      if (url === "/lectures?subject_id=1") return [];
      if (url === "/lectures?subject_id=2") return [];
      if (url === "/subjects/1/batches") return [{ id: 10, batchname: "OS-Batch" }];
      if (url === "/subjects/2/batches") return [{ id: 20, batchname: "DB-Batch" }];
      if (url === "/batches/10/students") {
        // Slow response for Subject 1
        await new Promise((r) => setTimeout(r, 50));
        return [{ id: 101 }];
      }
      if (url === "/batches/20/students") {
        // Fast response for Subject 2
        await new Promise((r) => setTimeout(r, 10));
        return [{ id: 201 }, { id: 202 }];
      }
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  controller.loadData(1);

  // User immediately switches to Subject 2
  controller.subjectId = 2;
  await controller.loadData(2);

  // Wait for all promises
  await new Promise((r) => setTimeout(r, 70));

  // Must only contain Subject 2's batches
  assert.equal(controller.realBatches.length, 1);
  assert.equal(controller.realBatches[0].id, 20);
  assert.equal(controller.getBatchStudentCountText(20), "2 students");
  // Old batch 10 must not be present
  assert.equal(controller.batchStudentsMap[10], undefined);
});

test("8. Subject creation in FacultySubjects has NO artificial delay", async () => {
  const startTime = Date.now();
  const mockApi = {
    post: async (url, data) => ({ id: 99, name: data.name }),
    get: async (url) => [{ id: 99, name: "New Sub", lecture_count: 0 }],
  };

  const controller = new FacultySubjectsController(mockApi);
  controller.isModalOpen = true;

  const success = await controller.handleCreateSubject("New Sub");
  const elapsed = Date.now() - startTime;

  assert.equal(success, true);
  assert.equal(controller.isModalOpen, false, "Modal must close immediately");
  assert.ok(elapsed < 200, `Expected subject creation to complete in <200ms, took ${elapsed}ms`);
  assert.ok(controller.pageSuccessMsg.includes("New Sub"));
  assert.equal(controller.realSubjects.length, 1);
});

test("9. Batch creation in FacultySubjectDetails has NO artificial delay", async () => {
  const startTime = Date.now();
  const mockApi = {
    post: async (url, data) => ({ id: 501, batchname: data.batchname }),
    get: async (url) => {
      if (url === "/subjects/1/batches") return [{ id: 501, batchname: "New Batch" }];
      if (url === "/batches/501/students") return [];
      return [];
    },
  };

  const controller = new FacultySubjectDetailsController(mockApi, 1);
  controller.isBatchModalOpen = true;

  const success = await controller.handleCreateBatch("New Batch");
  const elapsed = Date.now() - startTime;

  assert.equal(success, true);
  assert.equal(controller.isBatchModalOpen, false, "Batch modal must close immediately");
  assert.ok(elapsed < 200, `Expected batch creation to complete in <200ms, took ${elapsed}ms`);
  assert.ok(controller.batchPageSuccessMsg.includes("New Batch"));
  assert.equal(controller.realBatches.length, 1);
});

test("10. Static source code verification: No artificial delays & decoupled calls", () => {
  const subFile = path.resolve(__dirname, "../pages/faculty/FacultySubjects.jsx");
  const subContent = fs.readFileSync(subFile, "utf-8");

  // No 1000ms delay in FacultySubjects
  assert.ok(!subContent.includes("setTimeout"), "FacultySubjects should not contain artificial setTimeout delays");
  // No /lectures call in FacultySubjects
  assert.ok(!subContent.includes('apiClient.get("/lectures")'), "FacultySubjects should not fetch /lectures");

  const detFile = path.resolve(__dirname, "../pages/faculty/FacultySubjectDetails.jsx");
  const detContent = fs.readFileSync(detFile, "utf-8");

  // No 1000ms delay in FacultySubjectDetails
  assert.ok(!detContent.includes("setTimeout"), "FacultySubjectDetails should not contain artificial setTimeout delays");
  // Uses subject-filtered lectures
  assert.ok(
    detContent.includes("lectures?subject_id="),
    "FacultySubjectDetails should filter lectures by subject_id"
  );
  // Uses decoupled roster
  assert.ok(
    detContent.includes("rosterSubjectIdRef"),
    "FacultySubjectDetails should use rosterSubjectIdRef for stale response protection"
  );
});
