import { test } from "node:test";
import assert from "node:assert/strict";

/**
 * Encapsulated Faculty Transcript Controller
 * Mirrors exact logic in FacultyLectureDetails.jsx
 */
class FacultyTranscriptController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.lectureId = null;
    this.transcriptStatus = "loading";
    this.transcriptError = null;
    this.realTranscript = null;
    this.transcriptSegments = [];
    this.transcriptRequestId = 0;
    this.isMounted = true;
  }

  setLectureId(id) {
    this.lectureId = id;
    return this.fetchTranscriptData(id);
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
        // Late response dropped (F2-U1)
        return;
      }

      this.realTranscript = data;
      this.transcriptStatus = data.status || "completed";
      this.transcriptError = data.error_message || null;
      this.transcriptSegments = data.segments || (data.raw_text ? [{ id: 1, text: data.raw_text }] : []);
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
        this.transcriptError = null;
      } else {
        this.transcriptStatus = "failed";
        this.transcriptError = err?.message || "Failed to fetch transcript";
      }
    }
  }

  renderView() {
    if (this.transcriptStatus === "loading") {
      return {
        view: "LOADING_SPINNER",
        title: "Loading Transcript...",
        isUnavailable: false,
      };
    }
    if (this.transcriptStatus === "processing") {
      return {
        view: "PROCESSING_SPINNER",
        title: "Transcribing Lecture Audio...",
        isUnavailable: false,
      };
    }
    if (this.transcriptStatus === "uploaded") {
      return {
        view: "TRANSCRIPT_NOT_AVAILABLE_YET",
        title: "Transcript Not Available Yet",
        isUnavailable: true,
        action: "Transcribe Audio",
      };
    }
    if (this.transcriptStatus === "failed") {
      return {
        view: "TRANSCRIPTION_ERROR",
        title: "Transcription Error",
        error: this.transcriptError,
        isUnavailable: false,
        canRetry: true,
      };
    }
    return {
      view: "TRANSCRIPT_CONTENT",
      segments: this.transcriptSegments,
      isUnavailable: false,
    };
  }
}

/**
 * Encapsulated Student Transcript Controller
 * Mirrors exact logic in StudentTranscript.jsx
 */
class StudentTranscriptController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.lectureId = null;
    this.loading = true;
    this.error = null;
    this.errorStatus = null;
    this.transcriptData = null;
    this.requestId = 0;
    this.isMounted = true;
  }

  setLectureId(id) {
    this.lectureId = id;
    return this.fetchTranscript(id);
  }

  async fetchTranscript(targetLecId) {
    if (!targetLecId) return;
    const currentRequestId = ++this.requestId;

    this.loading = true;
    this.error = null;
    this.errorStatus = null;

    try {
      const data = await this.apiClient.get(`/lectures/${targetLecId}/transcript`);
      if (
        !this.isMounted ||
        currentRequestId !== this.requestId ||
        String(targetLecId) !== String(this.lectureId)
      ) {
        return;
      }
      this.transcriptData = data;
    } catch (err) {
      if (
        !this.isMounted ||
        currentRequestId !== this.requestId ||
        String(targetLecId) !== String(this.lectureId)
      ) {
        return;
      }
      this.errorStatus = err?.status || 500;
      this.error = err?.message || "Failed to load transcript.";
      this.transcriptData = null;
    } finally {
      if (
        this.isMounted &&
        currentRequestId === this.requestId &&
        String(targetLecId) === String(this.lectureId)
      ) {
        this.loading = false;
      }
    }
  }

  renderView() {
    const tabs = ["Notes", "Flashcards", "Quiz", "Transcript", "Glossary", "Ask"];

    if (this.loading) {
      return {
        tabs,
        view: "LOADING_SPINNER",
        isUnavailable: false,
      };
    }
    if (this.errorStatus === 403 || this.errorStatus === 404) {
      return {
        tabs,
        view: "UNAVAILABLE",
        title: "Transcript unavailable",
        isUnavailable: true,
      };
    }
    if (this.error) {
      return {
        tabs,
        view: "ERROR_STATE",
        title: "Failed to load transcript",
        error: this.error,
        canRetry: true,
        isUnavailable: false,
      };
    }
    if (this.transcriptData?.status === "processing") {
      return {
        tabs,
        view: "PROCESSING",
        title: "Transcription in progress",
        isUnavailable: false,
      };
    }
    if (this.transcriptData?.status === "failed") {
      return {
        tabs,
        view: "FAILED",
        title: "Transcription failed",
        isUnavailable: false,
      };
    }
    return {
      tabs,
      view: "TRANSCRIPT_CONTENT",
      data: this.transcriptData,
      isUnavailable: false,
    };
  }
}

// ============================================================================
// TESTS
// ============================================================================

test("1. Initial loading does not display the unavailable message", async () => {
  let resolvePending;
  const pendingPromise = new Promise((resolve) => {
    resolvePending = resolve;
  });

  const mockApi = {
    get: async () => pendingPromise,
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  const studentCtrl = new StudentTranscriptController(mockApi);

  // Trigger initial fetch
  const p1 = facultyCtrl.setLectureId(101);
  const p2 = studentCtrl.setLectureId(101);

  // While request is in-flight:
  const facultyView = facultyCtrl.renderView();
  assert.equal(facultyView.view, "LOADING_SPINNER");
  assert.equal(facultyView.isUnavailable, false);
  assert.notEqual(facultyView.view, "TRANSCRIPT_NOT_AVAILABLE_YET");

  const studentView = studentCtrl.renderView();
  assert.equal(studentView.view, "LOADING_SPINNER");
  assert.equal(studentView.isUnavailable, false);
  assert.notEqual(studentView.view, "UNAVAILABLE");
  // Student navigation tabs are visible even while loading
  assert.deepEqual(studentView.tabs, ["Notes", "Flashcards", "Quiz", "Transcript", "Glossary", "Ask"]);

  // Resolve pending call
  resolvePending({ status: "completed", raw_text: "Lecture text" });
  await Promise.all([p1, p2]);
});

test("2. Successful transcript response displays transcript content", async () => {
  const mockApi = {
    get: async () => ({
      id: 5,
      lecture_id: 101,
      status: "completed",
      raw_text: "Welcome to operating systems.",
      segments: [{ id: 1, text: "Welcome to operating systems." }],
    }),
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  await facultyCtrl.setLectureId(101);

  const facultyView = facultyCtrl.renderView();
  assert.equal(facultyView.view, "TRANSCRIPT_CONTENT");
  assert.equal(facultyView.segments.length, 1);
  assert.equal(facultyView.isUnavailable, false);

  const studentCtrl = new StudentTranscriptController(mockApi);
  await studentCtrl.setLectureId(101);

  const studentView = studentCtrl.renderView();
  assert.equal(studentView.view, "TRANSCRIPT_CONTENT");
  assert.equal(studentView.data.status, "completed");
  assert.equal(studentView.isUnavailable, false);
});

test("3. Genuine 404 displays unavailable state and preserves tabs", async () => {
  const notFoundError = new Error("Transcript not found for this lecture");
  notFoundError.status = 404;

  const mockApi = {
    get: async () => {
      throw notFoundError;
    },
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  await facultyCtrl.setLectureId(102);

  const facultyView = facultyCtrl.renderView();
  assert.equal(facultyView.view, "TRANSCRIPT_NOT_AVAILABLE_YET");
  assert.equal(facultyView.isUnavailable, true);
  assert.equal(facultyView.action, "Transcribe Audio");

  const studentCtrl = new StudentTranscriptController(mockApi);
  await studentCtrl.setLectureId(102);

  const studentView = studentCtrl.renderView();
  assert.equal(studentView.view, "UNAVAILABLE");
  assert.equal(studentView.title, "Transcript unavailable");
  assert.equal(studentView.isUnavailable, true);
  // Navigation tabs MUST remain available so student can view Notes/Quiz
  assert.deepEqual(studentView.tabs, ["Notes", "Flashcards", "Quiz", "Transcript", "Glossary", "Ask"]);
});

test("4. Processing response displays processing state", async () => {
  const mockApi = {
    get: async () => ({
      id: 6,
      lecture_id: 103,
      status: "processing",
    }),
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  await facultyCtrl.setLectureId(103);

  const facultyView = facultyCtrl.renderView();
  assert.equal(facultyView.view, "PROCESSING_SPINNER");
  assert.equal(facultyView.isUnavailable, false);

  const studentCtrl = new StudentTranscriptController(mockApi);
  await studentCtrl.setLectureId(103);

  const studentView = studentCtrl.renderView();
  assert.equal(studentView.view, "PROCESSING");
  assert.equal(studentView.isUnavailable, false);
});

test("5. Server/network error displays error state rather than unavailable state", async () => {
  const serverError = new Error("Internal Server Error");
  serverError.status = 500;

  const mockApi = {
    get: async () => {
      throw serverError;
    },
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  await facultyCtrl.setLectureId(104);

  const facultyView = facultyCtrl.renderView();
  assert.equal(facultyView.view, "TRANSCRIPTION_ERROR");
  assert.equal(facultyView.canRetry, true);
  assert.notEqual(facultyView.view, "TRANSCRIPT_NOT_AVAILABLE_YET");

  const studentCtrl = new StudentTranscriptController(mockApi);
  await studentCtrl.setLectureId(104);

  const studentView = studentCtrl.renderView();
  assert.equal(studentView.view, "ERROR_STATE");
  assert.equal(studentView.canRetry, true);
  assert.notEqual(studentView.view, "UNAVAILABLE");
});

test("6. Late response from a previous lecture cannot overwrite current lecture's transcript state", async () => {
  let resolveLecture1;
  const lecture1Promise = new Promise((resolve) => {
    resolveLecture1 = resolve;
  });

  const mockApi = {
    get: async (endpoint) => {
      if (endpoint === "/lectures/1/transcript") {
        return lecture1Promise;
      }
      if (endpoint === "/lectures/2/transcript") {
        return {
          id: 2,
          lecture_id: 2,
          status: "completed",
          raw_text: "Lecture 2 text",
          segments: [{ id: 1, text: "Lecture 2 text" }],
        };
      }
      throw new Error("Unknown lecture");
    },
  };

  const facultyCtrl = new FacultyTranscriptController(mockApi);
  const studentCtrl = new StudentTranscriptController(mockApi);

  // Step 1: User navigates to Lecture 1 (starts async fetch)
  const p1Faculty = facultyCtrl.setLectureId(1);
  const p1Student = studentCtrl.setLectureId(1);

  // Step 2: User immediately switches to Lecture 2 before Lecture 1 returns
  await facultyCtrl.setLectureId(2);
  await studentCtrl.setLectureId(2);

  // At this moment, Lecture 2 has completed
  assert.equal(facultyCtrl.realTranscript.lecture_id, 2);
  assert.equal(studentCtrl.transcriptData.lecture_id, 2);

  // Step 3: Delayed response for Lecture 1 finally arrives (e.g. out of order network response)
  resolveLecture1({
    id: 1,
    lecture_id: 1,
    status: "completed",
    raw_text: "Lecture 1 text (OLD)",
    segments: [{ id: 1, text: "Lecture 1 text (OLD)" }],
  });
  await Promise.all([p1Faculty, p1Student]);

  // Step 4: Verify Lecture 1 response was dropped and Lecture 2 remains active
  assert.equal(facultyCtrl.realTranscript.lecture_id, 2);
  assert.equal(facultyCtrl.transcriptSegments[0].text, "Lecture 2 text");
  assert.equal(studentCtrl.transcriptData.lecture_id, 2);
  assert.equal(studentCtrl.transcriptData.raw_text, "Lecture 2 text");
});

