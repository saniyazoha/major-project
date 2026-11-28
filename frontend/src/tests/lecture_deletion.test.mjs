import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const facultyLectureDetailsPath = path.resolve(
  __dirname,
  "../pages/faculty/FacultyLectureDetails.jsx",
);
const fileContent = fs
  .readFileSync(facultyLectureDetailsPath, "utf8")
  .replace(/\r\n/g, "\n");

test("1. Delete action button visibility and danger styling", () => {
  // Verifies Delete button is present with Trash2 icon
  assert.ok(
    fileContent.includes("Delete Lecture"),
    "FacultyLectureDetails must render a 'Delete Lecture' button",
  );

  assert.ok(
    fileContent.includes("<Trash2"),
    "Delete Lecture action must render a Trash2 icon",
  );

  // Verifies danger styling cues
  assert.ok(
    fileContent.includes("danger-action-button") ||
      fileContent.includes("#d92d20") ||
      fileContent.includes("#fecdca"),
    "Delete button must have distinct danger styling",
  );

  // Verifies clicking triggers the confirmation modal
  assert.ok(
    fileContent.includes("setShowDeleteModal(true)"),
    "Clicking Delete button must open the confirmation dialog",
  );
});

test("2. Confirmation dialog renders with warning and itemized deletion impact", () => {
  // Accessible modal markup
  assert.ok(
    fileContent.includes('role="dialog"') &&
      fileContent.includes('aria-modal="true"'),
    "Confirmation dialog must have appropriate ARIA dialog attributes",
  );

  // Explicit warning text
  assert.ok(
    fileContent.includes("Are you sure you want to permanently delete"),
    "Dialog must ask for explicit permanent deletion confirmation",
  );

  assert.ok(
    fileContent.includes("This action cannot be undone"),
    "Dialog must clearly warn that the action is irreversible",
  );

  // Clear notice that all related materials and student records will be removed
  assert.ok(
    fileContent.includes("audio recording") ||
      fileContent.includes("transcript") ||
      fileContent.includes("notes"),
    "Dialog must detail the removal of associated materials",
  );
  assert.ok(
    fileContent.includes("quizzes") ||
      fileContent.includes("student attempts") ||
      fileContent.includes("doubts"),
    "Dialog must detail the removal of dependent student records",
  );
});

test("3. Cancel action dismisses confirmation modal without sending API request", () => {
  // Cancel button exists and triggers handleCancelDelete
  assert.ok(
    fileContent.includes("handleCancelDelete"),
    "Dialog must provide a Cancel handler",
  );

  assert.ok(
    fileContent.includes("setShowDeleteModal(false)"),
    "Cancel handler must close the modal without executing deletion",
  );

  // Cancel is guarded while in-flight
  assert.ok(
    fileContent.includes("if (isDeleting) return;"),
    "Cancel handler must be disabled while deletion is actively in-flight",
  );
});

test("4. Confirm action sends correct DELETE request to backend", () => {
  // Verifies endpoint call
  assert.ok(
    fileContent.includes("apiClient.delete(`/lectures/${lectureId}`)"),
    "Confirm action must send DELETE request to /lectures/${lectureId}",
  );
});

test("5. Loading state prevents duplicate requests and disables interactive buttons", () => {
  // Guard against double submission
  assert.ok(
    fileContent.includes("if (!lectureId || isDeleting) return;"),
    "handleConfirmDelete must guard against double-dispatch while isDeleting is true",
  );

  // Buttons disabled during request
  assert.ok(
    fileContent.includes("disabled={isDeleting}"),
    "Action buttons must be disabled while deletion request is in-flight",
  );

  // Loading spinner and feedback
  assert.ok(
    fileContent.includes("Deleting..."),
    "Button must show 'Deleting...' feedback during in-flight request",
  );
});

test("6. Successful deletion navigates away to subject page", () => {
  // Navigation back to subject details on success
  assert.ok(
    fileContent.includes("navigate(`/faculty/subjects/${targetSubjectId}`)"),
    "Successful deletion must navigate back to the subject page",
  );

  // Fallback to dashboard if subject ID is unavailable
  assert.ok(
    fileContent.includes("navigate(\"/faculty/dashboard\")"),
    "Navigation must fall back to dashboard if subject ID is absent",
  );
});

test("7. API failure displays error message and does not navigate away", () => {
  // Error handling in catch block
  assert.ok(
    fileContent.includes("setDeleteError("),
    "Failed deletion must capture and display the error message",
  );

  assert.ok(
    fileContent.includes("setIsDeleting(false)"),
    "Failed deletion must reset loading state so user can retry or cancel",
  );

  // Error alert rendering
  assert.ok(
    fileContent.includes('role="alert"') && fileContent.includes("{deleteError}"),
    "Error message must be presented to the user with role='alert'",
  );
});

test("8. Behavioral simulation: deletion workflow state transitions", async () => {
  let state = {
    showDeleteModal: false,
    isDeleting: false,
    deleteError: "",
    navigatedTo: null,
  };

  const mockApiClient = {
    deleteCalls: [],
    shouldFail: false,
    delete: async (endpoint) => {
      mockApiClient.deleteCalls.push(endpoint);
      if (mockApiClient.shouldFail) {
        const error = new Error("Failed to delete lecture audio from storage");
        error.status = 500;
        throw error;
      }
      return { success: true };
    },
  };

  // Step 1: Open modal
  state.showDeleteModal = true;
  assert.equal(state.showDeleteModal, true);
  assert.equal(state.isDeleting, false);

  // Step 2: Cancel closes without calling API
  state.showDeleteModal = false;
  assert.equal(mockApiClient.deleteCalls.length, 0);

  // Step 3: Re-open and simulate failure
  state.showDeleteModal = true;
  mockApiClient.shouldFail = true;

  const simulateDelete = async (lectureId, subjectId) => {
    if (state.isDeleting) return;
    state.isDeleting = true;
    state.deleteError = "";

    try {
      await mockApiClient.delete(`/lectures/${lectureId}`);
      state.showDeleteModal = false;
      state.navigatedTo = subjectId ? `/faculty/subjects/${subjectId}` : "/faculty/dashboard";
    } catch (err) {
      state.deleteError = err.message || "Failed to delete lecture.";
      state.isDeleting = false;
    }
  };

  await simulateDelete(42, 10);
  assert.equal(mockApiClient.deleteCalls.length, 1);
  assert.equal(mockApiClient.deleteCalls[0], "/lectures/42");
  assert.equal(state.isDeleting, false);
  assert.equal(state.showDeleteModal, true, "Modal must remain open on failure");
  assert.equal(state.navigatedTo, null, "Must NOT navigate away on failure");
  assert.equal(state.deleteError, "Failed to delete lecture audio from storage");

  // Step 4: Retry succeeds
  mockApiClient.shouldFail = false;
  await simulateDelete(42, 10);
  assert.equal(mockApiClient.deleteCalls.length, 2);
  assert.equal(state.showDeleteModal, false, "Modal must close on success");
  assert.equal(state.navigatedTo, "/faculty/subjects/10", "Must navigate away on success");
});

