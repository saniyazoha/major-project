import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

/**
 * Encapsulated Faculty Lecture Lifecycle Controller
 * Mirrors exact logic in FacultyLectureDetails.jsx
 */
class FacultyLectureController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.lectureId = null;

    // Metadata state
    this.realBackendLecture = null;
    this.isLectureLoading = true;
    this.lectureError = null;
    this.lectureErrorStatus = null;
    this.lectureRequestId = 0;

    // Transcript state
    this.realTranscript = null;
    this.transcriptStatus = "loading";
    this.transcriptError = null;
    this.transcriptSegments = [];
    this.transcriptRequestId = 0;

    // Materials state
    this.packageLoaded = false;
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

    this.packageRequestId = 0;
    this.isMounted = true;
  }

  setLectureId(id) {
    this.lectureId = id;

    // Synchronized reset on lecture switch (Unit E)
    this.realBackendLecture = null;
    this.isLectureLoading = true;
    this.lectureError = null;
    this.lectureErrorStatus = null;

    this.realTranscript = null;
    this.transcriptStatus = "loading";
    this.transcriptSegments = [];
    this.transcriptError = null;

    this.packageLoaded = false;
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

    return Promise.allSettled([
      this.fetchLectureDetails(id),
      this.fetchTranscriptData(id),
    ]);
  }

  async fetchLectureDetails(targetLecId) {
    if (!targetLecId) return;
    const currentRequestId = ++this.lectureRequestId;

    this.isLectureLoading = true;
    this.lectureError = null;
    this.lectureErrorStatus = null;

    try {
      const data = await this.apiClient.get(`/lectures/${targetLecId}`);
      if (
        !this.isMounted ||
        currentRequestId !== this.lectureRequestId ||
        String(this.lectureId) !== String(targetLecId)
      ) {
        return;
      }
      this.realBackendLecture = data;
      this.lectureError = null;
      this.lectureErrorStatus = null;

      // Auto-trigger package fetch if draft or broadcast
      const rawStatus = (data.status || "").toLowerCase();
      if ((rawStatus === "draft" || rawStatus === "broadcast") && !this.packageLoaded) {
        this.fetchGeneratedPackage(targetLecId);
      }
    } catch (err) {
      if (
        !this.isMounted ||
        currentRequestId !== this.lectureRequestId ||
        String(this.lectureId) !== String(targetLecId)
      ) {
        return;
      }
      const status = err?.status || 500;
      this.lectureErrorStatus = status;
      this.lectureError = err?.message || "Failed to load lecture details.";
      this.realBackendLecture = null;
    } finally {
      if (
        this.isMounted &&
        currentRequestId === this.lectureRequestId &&
        String(this.lectureId) === String(targetLecId)
      ) {
        this.isLectureLoading = false;
      }
    }
  }

  async fetchTranscriptData(targetLecId) {
    if (!targetLecId) return;
    const currentRequestId = ++this.transcriptRequestId;

    this.transcriptStatus = "loading";
    this.transcriptError = null;

    try {
      const data = await this.apiClient.get(`/lectures/${targetLecId}/transcript`);
      if (
        !this.isMounted ||
        currentRequestId !== this.transcriptRequestId ||
        String(this.lectureId) !== String(targetLecId)
      ) {
        return;
      }

      this.realTranscript = data;
      this.transcriptStatus = data.status || "completed";
      this.transcriptSegments = data.segments || [{ id: 1, text: data.raw_text || "" }];
    } catch (err) {
      if (
        !this.isMounted ||
        currentRequestId !== this.transcriptRequestId ||
        String(this.lectureId) !== String(targetLecId)
      ) {
        return;
      }

      if (err?.status === 404) {
        this.realTranscript = null;
        this.transcriptStatus = "uploaded";
        this.transcriptSegments = [];
      } else {
        this.transcriptStatus = "failed";
        this.transcriptError = err?.message || "Failed to fetch transcript";
      }
    }
  }

  async fetchGeneratedPackage(lecId) {
    if (!lecId) return;
    const currentRequestId = ++this.packageRequestId;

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
        const noteData = await this.apiClient.get(`/lectures/${lecId}/notes`);
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (noteData && noteData.markdown_content) {
          this.notes = noteData.markdown_content;
        }
      } catch (err) {
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (err?.status !== 404) {
          this.notesError = err?.message || "Failed to load notes.";
        }
      } finally {
        if (
          this.isMounted &&
          currentRequestId === this.packageRequestId &&
          String(this.lectureId) === String(lecId)
        ) {
          this.notesLoading = false;
        }
      }
    };

    const fetchFlashcards = async () => {
      try {
        const fcData = await this.apiClient.get(`/lectures/${lecId}/flashcards`);
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (Array.isArray(fcData)) {
          this.flashcards = fcData;
        }
      } catch (err) {
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (err?.status !== 404) {
          this.flashcardsError = err?.message || "Failed to load flashcards.";
        }
      } finally {
        if (
          this.isMounted &&
          currentRequestId === this.packageRequestId &&
          String(this.lectureId) === String(lecId)
        ) {
          this.flashcardsLoading = false;
        }
      }
    };

    const fetchQuizzes = async () => {
      try {
        const qData = await this.apiClient.get(`/lectures/${lecId}/quizzes`);
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (Array.isArray(qData)) {
          this.quizQuestions = qData;
        }
      } catch (err) {
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (err?.status !== 404) {
          this.quizzesError = err?.message || "Failed to load quizzes.";
        }
      } finally {
        if (
          this.isMounted &&
          currentRequestId === this.packageRequestId &&
          String(this.lectureId) === String(lecId)
        ) {
          this.quizzesLoading = false;
        }
      }
    };

    const fetchGlossary = async () => {
      try {
        const gData = await this.apiClient.get(`/lectures/${lecId}/glossary`);
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (Array.isArray(gData)) {
          this.glossaryItems = gData;
        }
      } catch (err) {
        if (
          !this.isMounted ||
          currentRequestId !== this.packageRequestId ||
          String(this.lectureId) !== String(lecId)
        ) {
          return;
        }
        if (err?.status !== 404) {
          this.glossaryError = err?.message || "Failed to load glossary.";
        }
      } finally {
        if (
          this.isMounted &&
          currentRequestId === this.packageRequestId &&
          String(this.lectureId) === String(lecId)
        ) {
          this.glossaryLoading = false;
        }
      }
    };

    await Promise.allSettled([
      fetchNotes(),
      fetchFlashcards(),
      fetchQuizzes(),
      fetchGlossary(),
    ]);

    if (
      this.isMounted &&
      currentRequestId === this.packageRequestId &&
      String(this.lectureId) === String(lecId)
    ) {
      this.packageLoaded = true;
    }
  }

  renderMainView() {
    if (this.isLectureLoading) {
      return {
        view: "LOADING_SPINNER",
        title: "Loading Lecture...",
        isNotFound: false,
      };
    }
    if (this.lectureErrorStatus === 404) {
      return {
        view: "LECTURE_NOT_FOUND",
        title: "Lecture not found",
        isNotFound: true,
      };
    }
    if (this.lectureErrorStatus === 403) {
      return {
        view: "ACCESS_DENIED",
        title: "Access Denied",
        isNotFound: false,
      };
    }
    if (this.lectureError) {
      return {
        view: "SERVER_ERROR",
        title: "Failed to load lecture",
        canRetry: true,
        isNotFound: false,
      };
    }
    if (!this.realBackendLecture) {
      return {
        view: "LECTURE_NOT_FOUND",
        title: "Lecture not found",
        isNotFound: true,
      };
    }
    return {
      view: "LECTURE_CONTENT",
      data: this.realBackendLecture,
      isNotFound: false,
    };
  }

  renderGenerationStateCard() {
    const rawStatus = (this.realBackendLecture?.status || "").toLowerCase();

    const hasAnyMaterials =
      Boolean(this.notes) ||
      this.flashcards.length > 0 ||
      this.quizQuestions.length > 0 ||
      this.packageLoaded;

    if (rawStatus === "draft" || rawStatus === "broadcast" || hasAnyMaterials) {
      return null;
    }

    if (this.isLectureLoading || this.transcriptStatus === "loading") {
      return {
        view: "CHECKING_STATUS",
        title: "Checking Content Status...",
        isPrerequisite: false,
      };
    }

    const isTranscriptReady = this.transcriptStatus === "completed";

    return {
      view: isTranscriptReady ? "PACKAGE_NOT_GENERATED" : "TRANSCRIPT_REQUIRED_FIRST",
      title: isTranscriptReady ? "AI Learning Package Not Generated Yet" : "Transcript Required First",
      isPrerequisite: true,
    };
  }

  renderNotesSection() {
    const card = this.renderGenerationStateCard();
    if (card) return card;

    if (this.notesLoading) {
      return {
        view: "LOADING_NOTES",
        title: "Loading Notes...",
      };
    }
    if (this.notesError) {
      return {
        view: "NOTES_ERROR",
        error: this.notesError,
        canRetry: true,
      };
    }
    return {
      view: "NOTES_CONTENT",
      content: this.notes || "No notes generated yet.",
    };
  }

  renderFlashcardsSection() {
    const card = this.renderGenerationStateCard();
    if (card) return card;

    if (this.flashcardsLoading) {
      return {
        view: "LOADING_FLASHCARDS",
        title: "Loading Flashcards...",
      };
    }
    if (this.flashcardsError) {
      return {
        view: "FLASHCARDS_ERROR",
        error: this.flashcardsError,
        canRetry: true,
      };
    }
    return {
      view: "FLASHCARDS_CONTENT",
      cards: this.flashcards,
    };
  }

  renderQuizSection() {
    const card = this.renderGenerationStateCard();
    if (card) return card;

    if (this.quizzesLoading) {
      return {
        view: "LOADING_QUIZ",
        title: "Loading Quiz...",
      };
    }
    if (this.quizzesError) {
      return {
        view: "QUIZ_ERROR",
        error: this.quizzesError,
        canRetry: true,
      };
    }
    return {
      view: "QUIZ_CONTENT",
      questions: this.quizQuestions,
    };
  }
}

// ============================================================================
// TESTS (Covering Items 1 to 10)
// ============================================================================

test("1. Lecture metadata pending does not show 'Lecture Not Found'", async () => {
  let resolveMetadata;
  const metadataPromise = new Promise((resolve) => {
    resolveMetadata = resolve;
  });

  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/201") return metadataPromise;
      if (url === "/lectures/201/transcript") return { status: "completed" };
      throw new Error("404");
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  const p = ctrl.setLectureId(201);

  // During in-flight request:
  const view = ctrl.renderMainView();
  assert.equal(view.view, "LOADING_SPINNER");
  assert.equal(view.isNotFound, false);
  assert.notEqual(view.view, "LECTURE_NOT_FOUND");

  resolveMetadata({ id: 201, title: "Operating Systems", status: "broadcast" });
  await p;
});

test("2. Confirmed lecture 404 displays the correct not-found state", async () => {
  const notFoundErr = new Error("Lecture not found");
  notFoundErr.status = 404;

  const mockApi = {
    get: async () => {
      throw notFoundErr;
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  await ctrl.setLectureId(999);

  const view = ctrl.renderMainView();
  assert.equal(view.view, "LECTURE_NOT_FOUND");
  assert.equal(view.isNotFound, true);
  assert.equal(view.title, "Lecture not found");
});

test("3. Network/server failure displays retry rather than not-found", async () => {
  const serverErr = new Error("Gateway Timeout");
  serverErr.status = 504;

  const mockApi = {
    get: async () => {
      throw serverErr;
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  await ctrl.setLectureId(202);

  const view = ctrl.renderMainView();
  assert.equal(view.view, "SERVER_ERROR");
  assert.equal(view.canRetry, true);
  assert.equal(view.isNotFound, false);
  assert.notEqual(view.view, "LECTURE_NOT_FOUND");
});

test("4. Transcript pending does not show unavailable", async () => {
  let resolveTranscript;
  const transcriptPromise = new Promise((resolve) => {
    resolveTranscript = resolve;
  });

  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/203") return { id: 203, status: "broadcast" };
      if (url === "/lectures/203/transcript") return transcriptPromise;
      return {};
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  const p = ctrl.setLectureId(203);

  // Before transcript resolves
  assert.equal(ctrl.transcriptStatus, "loading");
  assert.notEqual(ctrl.transcriptStatus, "uploaded");

  resolveTranscript({ id: 1, status: "completed", raw_text: "Transcript content" });
  await p;
});

test("5. Generated materials pending does not show empty states", async () => {
  let resolveNotes;
  let resolveFlashcards;
  let resolveQuizzes;

  const notesPromise = new Promise((res) => { resolveNotes = res; });
  const fcPromise = new Promise((res) => { resolveFlashcards = res; });
  const quizPromise = new Promise((res) => { resolveQuizzes = res; });

  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/204") return { id: 204, status: "broadcast" };
      if (url === "/lectures/204/transcript") return { status: "completed" };
      if (url === "/lectures/204/notes") return notesPromise;
      if (url === "/lectures/204/flashcards") return fcPromise;
      if (url === "/lectures/204/quizzes") return quizPromise;
      if (url === "/lectures/204/glossary") return [];
      throw new Error("404");
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  const p = ctrl.setLectureId(204);

  // Wait for metadata to resolve so fetchGeneratedPackage is invoked
  await new Promise((r) => setTimeout(r, 10));

  const notesSection = ctrl.renderNotesSection();
  const fcSection = ctrl.renderFlashcardsSection();
  const quizSection = ctrl.renderQuizSection();

  assert.equal(notesSection.view, "LOADING_NOTES");
  assert.equal(fcSection.view, "LOADING_FLASHCARDS");
  assert.equal(quizSection.view, "LOADING_QUIZ");

  resolveNotes({ markdown_content: "# Topic 1" });
  resolveFlashcards([{ id: 1, question: "Q1", answer: "A1" }]);
  resolveQuizzes([{ id: 1, question: "What is OS?" }]);

  await p;
});

test("6. Previously generated notes and other materials appear after successful responses", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/205") return { id: 205, status: "broadcast" };
      if (url === "/lectures/205/transcript") return { status: "completed" };
      if (url === "/lectures/205/notes") return { markdown_content: "## Operating Systems Notes\nProcess Scheduling..." };
      if (url === "/lectures/205/flashcards") return [{ id: 10, question: "Q?", answer: "A!" }];
      if (url === "/lectures/205/quizzes") return [{ id: 20, question: "Quiz Q?", options_json: '["A","B"]', correct_answer: "A" }];
      if (url === "/lectures/205/glossary") return [{ term: "Kernel", definition: "Core of OS" }];
      throw new Error("404");
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  await ctrl.setLectureId(205);

  const notesSection = ctrl.renderNotesSection();
  assert.equal(notesSection.view, "NOTES_CONTENT");
  assert.ok(notesSection.content.includes("Operating Systems Notes"));

  const fcSection = ctrl.renderFlashcardsSection();
  assert.equal(fcSection.view, "FLASHCARDS_CONTENT");
  assert.equal(fcSection.cards.length, 1);

  const quizSection = ctrl.renderQuizSection();
  assert.equal(quizSection.view, "QUIZ_CONTENT");
  assert.equal(quizSection.questions.length, 1);

  assert.equal(ctrl.glossaryItems.length, 1);
  assert.equal(ctrl.glossaryItems[0].term, "Kernel");
});

test("7. One material request failing does not block the other material types", async () => {
  const serverError = new Error("Failed notes generation");
  serverError.status = 500;

  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/206") return { id: 206, status: "broadcast" };
      if (url === "/lectures/206/transcript") return { status: "completed" };
      if (url === "/lectures/206/notes") throw serverError; // Notes fail!
      if (url === "/lectures/206/flashcards") return [{ id: 11, question: "FC Q", answer: "FC A" }]; // Flashcards succeed!
      if (url === "/lectures/206/quizzes") return [{ id: 21, question: "Q?" }]; // Quizzes succeed!
      if (url === "/lectures/206/glossary") return [{ term: "Paging", definition: "Memory management" }]; // Glossary succeeds!
      throw new Error("404");
    },
  };

  const ctrl = new FacultyLectureController(mockApi);
  await ctrl.setLectureId(206);

  // Notes failed
  const notesSection = ctrl.renderNotesSection();
  assert.equal(notesSection.view, "NOTES_ERROR");
  assert.equal(notesSection.canRetry, true);

  // But flashcards, quiz, and glossary loaded independently!
  const fcSection = ctrl.renderFlashcardsSection();
  assert.equal(fcSection.view, "FLASHCARDS_CONTENT");
  assert.equal(fcSection.cards.length, 1);

  const quizSection = ctrl.renderQuizSection();
  assert.equal(quizSection.view, "QUIZ_CONTENT");
  assert.equal(quizSection.questions.length, 1);

  assert.equal(ctrl.glossaryItems.length, 1);
});

test("8. Switching lectures prevents stale responses from overwriting current content", async () => {
  let resolveLecture10;
  const lecture10Promise = new Promise((resolve) => {
    resolveLecture10 = resolve;
  });

  const mockApi = {
    get: async (url) => {
      if (url === "/lectures/10") return lecture10Promise;
      if (url === "/lectures/10/transcript") return lecture10Promise;
      if (url === "/lectures/10/notes") return { markdown_content: "OLD Lecture 10 Notes" };

      if (url === "/lectures/20") return { id: 20, title: "New Lecture 20", status: "broadcast" };
      if (url === "/lectures/20/transcript") return { status: "completed", raw_text: "Lecture 20 Transcript" };
      if (url === "/lectures/20/notes") return { markdown_content: "NEW Lecture 20 Notes" };
      if (url === "/lectures/20/flashcards") return [{ id: 99, question: "L20 Q" }];
      if (url === "/lectures/20/quizzes") return [];
      if (url === "/lectures/20/glossary") return [];

      throw new Error("404");
    },
  };

  const ctrl = new FacultyLectureController(mockApi);

  // 1. User starts loading Lecture 10
  const p1 = ctrl.setLectureId(10);

  // 2. User quickly switches to Lecture 20 before Lecture 10 completes
  await ctrl.setLectureId(20);

  assert.equal(ctrl.lectureId, 20);
  assert.equal(ctrl.realBackendLecture?.id, 20);
  assert.equal(ctrl.notes, "NEW Lecture 20 Notes");

  // 3. Delayed Lecture 10 metadata and transcript arrive out of order
  resolveLecture10({ id: 10, title: "Old Lecture 10", status: "broadcast" });
  await p1;

  // 4. Verify Lecture 10 response was dropped and Lecture 20 remains active
  assert.equal(ctrl.lectureId, 20);
  assert.equal(ctrl.realBackendLecture?.id, 20);
  assert.equal(ctrl.notes, "NEW Lecture 20 Notes");
});

test("9. Transcript prerequisite messages do not appear during loading", async () => {
  const ctrl = new FacultyLectureController({});

  // When lecture metadata is loading:
  ctrl.isLectureLoading = true;
  ctrl.transcriptStatus = "loading";
  let stateCard = ctrl.renderGenerationStateCard();
  assert.equal(stateCard.view, "CHECKING_STATUS");
  assert.equal(stateCard.isPrerequisite, false);
  assert.notEqual(stateCard.title, "Transcript Required First");

  // When metadata resolved (uploaded lecture) but transcript is still loading:
  ctrl.isLectureLoading = false;
  ctrl.realBackendLecture = { id: 100, status: "uploaded" };
  ctrl.transcriptStatus = "loading";
  stateCard = ctrl.renderGenerationStateCard();
  assert.equal(stateCard.view, "CHECKING_STATUS");
  assert.equal(stateCard.isPrerequisite, false);
  assert.notEqual(stateCard.title, "Transcript Required First");

  // Only when transcript is confirmed NOT completed for an unprocessed lecture:
  ctrl.transcriptStatus = "uploaded";
  stateCard = ctrl.renderGenerationStateCard();
  assert.equal(stateCard.view, "TRANSCRIPT_REQUIRED_FIRST");
  assert.equal(stateCard.isPrerequisite, true);
  assert.equal(stateCard.title, "Transcript Required First");
});

test("10. Faculty dashboard does not display the hardcoded metrics", () => {
  const dashboardFilePath = path.resolve(__dirname, "../pages/faculty/FacultyDashboard.jsx");
  const sourceCode = fs.readFileSync(dashboardFilePath, "utf-8");

  // Must not have hardcoded "78%" as AVG. QUIZ SCORE value
  assert.equal(
    sourceCode.includes('value: "78%"'),
    false,
    "FacultyDashboard.jsx should not contain hardcoded '78%' avg quiz score"
  );

  // Must not have hardcoded "145 WPM" as AVG. SPEAKING RATE value
  assert.equal(
    sourceCode.includes('value: "145 WPM"'),
    false,
    "FacultyDashboard.jsx should not contain hardcoded '145 WPM' avg speaking rate"
  );

  // Must display placeholder "—" when data is unavailable
  assert.equal(
    sourceCode.includes('"—"'),
    true,
    "FacultyDashboard.jsx should display placeholder '—'"
  );
});
