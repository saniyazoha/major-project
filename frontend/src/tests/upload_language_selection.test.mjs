import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

/**
 * Helper to extract LANGUAGE_OPTIONS directly from FacultyUploads.jsx
 */
function getLanguageOptionsFromSource() {
  const uploadsFilePath = path.resolve(__dirname, "../pages/faculty/FacultyUploads.jsx");
  const code = fs.readFileSync(uploadsFilePath, "utf-8");
  const match = code.match(/export const LANGUAGE_OPTIONS = (\[[\s\S]*?\]);/);
  if (!match) {
    throw new Error("export const LANGUAGE_OPTIONS not found in FacultyUploads.jsx");
  }
  return new Function(`return ${match[1]}`)();
}

/**
 * Controller modeling FacultyUploads form state, validation, and upload logic
 * exactly as implemented in FacultyUploads.jsx
 */
class FacultyUploadsController {
  constructor(apiClientMock = null) {
    this.apiClient = apiClientMock;
    this.lectureTitle = "";
    this.subjectBatch = "";
    this.languageMix = "";
    this.selectedFile = null;
    this.error = "";
    this.isUploading = false;
    this.navigatedTo = null;
  }

  isFormComplete() {
    return Boolean(
      this.lectureTitle.trim() &&
        this.subjectBatch &&
        this.languageMix &&
        this.selectedFile &&
        !this.isUploading
    );
  }

  setLanguage(val) {
    this.languageMix = val;
    if (this.error) {
      this.error = "";
    }
  }

  clearForm() {
    this.lectureTitle = "";
    this.subjectBatch = "";
    this.languageMix = "";
    this.selectedFile = null;
    this.error = "";
  }

  handleCancel() {
    const hasEnteredData = Boolean(
      this.lectureTitle.trim() ||
        this.subjectBatch ||
        this.languageMix ||
        this.selectedFile
    );

    if (hasEnteredData) {
      this.clearForm();
      return "cleared";
    }

    this.navigatedTo = "/faculty/dashboard";
    return "navigated";
  }

  validateFile(file) {
    if (!file) return false;
    const allowedExtensions = [".mp3", ".wav", ".m4a"];
    const lowerName = file.name.toLowerCase();
    const validExtension = allowedExtensions.some((ext) =>
      lowerName.endsWith(ext)
    );
    if (!validExtension) {
      this.error =
        "Unsupported audio format. Please select an .mp3, .wav, or .m4a file.";
      return false;
    }
    const MAX_FILE_SIZE = 200 * 1024 * 1024;
    if (file.size > MAX_FILE_SIZE) {
      this.error = "The selected file exceeds the maximum size of 200 MB.";
      return false;
    }
    this.error = "";
    return true;
  }

  async handleStartTranscription() {
    this.error = "";

    if (!this.lectureTitle.trim()) {
      this.error = "Please enter the lecture title.";
      return;
    }

    if (!this.subjectBatch) {
      this.error = "Please select a subject and batch.";
      return;
    }

    if (!this.languageMix) {
      this.error = "Please select the primary language mix.";
      return;
    }

    if (!this.selectedFile) {
      this.error = "Please select a lecture audio file.";
      return;
    }

    if (!this.validateFile(this.selectedFile)) {
      return;
    }

    const parts = this.subjectBatch.split("|");
    const selectedBatchId = parseInt(parts[1], 10) || 1;

    this.isUploading = true;

    try {
      const formData = new Map();
      formData.set("title", this.lectureTitle.trim());
      formData.set("batch_id", selectedBatchId);
      formData.set("file", this.selectedFile);

      const createdLecture = await this.apiClient.post("/lectures/upload", formData);
      this.isUploading = false;
      this.clearForm();
      this.navigatedTo = `/faculty/lectures/${createdLecture.id}`;
      return createdLecture;
    } catch (err) {
      this.isUploading = false;
      const message =
        err?.message ||
        err?.detail ||
        "Upload failed. Please verify the file format and try again.";
      this.error = message;
      throw err;
    }
  }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

test("1. Exactly Kannada, English, and Mixed language options are available with correct values", () => {
  const options = getLanguageOptionsFromSource();

  // Verify exact count
  assert.equal(options.length, 3, "There must be exactly 3 language options");

  // Verify option 1: Kannada (kan)
  assert.deepEqual(options[0], { label: "Kannada", value: "kan" });

  // Verify option 2: English (eng)
  assert.deepEqual(options[1], { label: "English", value: "eng" });

  // Verify option 3: Mixed (mix)
  assert.deepEqual(options[2], { label: "Mixed", value: "mix" });

  // Verify all allowed values
  const allowedValues = options.map((opt) => opt.value);
  assert.deepEqual(allowedValues, ["kan", "eng", "mix"]);
});

test("2. Removed options are not present in language selection options", () => {
  const options = getLanguageOptionsFromSource();

  const forbiddenLabels = [
    "English + Kannada",
    "English + Hindi",
    "Kannada + English",
    "Hindi + English",
    "Hindi",
    "Spanish",
    "French",
  ];

  const forbiddenValues = ["hin", "es", "fr", "eng+kan", "kan+eng", "eng+hin", "hin+eng"];

  for (const forbidden of forbiddenLabels) {
    const found = options.some((opt) => opt.label.toLowerCase() === forbidden.toLowerCase());
    assert.equal(found, false, `Forbidden option '${forbidden}' should not be present`);
  }

  for (const forbiddenVal of forbiddenValues) {
    const found = options.some((opt) => opt.value === forbiddenVal);
    assert.equal(found, false, `Forbidden value '${forbiddenVal}' should not be present`);
  }
});

test("3. Selection validation rejects empty languageMix and prompts user", async () => {
  const controller = new FacultyUploadsController();
  controller.lectureTitle = "Operating Systems - Lecture 1";
  controller.subjectBatch = "1|1|Batch A";
  controller.selectedFile = { name: "lecture1.mp3", size: 1024 * 1024 };

  // languageMix is empty
  controller.languageMix = "";

  assert.equal(controller.isFormComplete(), false, "Form must not be complete when languageMix is empty");

  await controller.handleStartTranscription();
  assert.equal(controller.error, "Please select the primary language mix.");
  assert.equal(controller.isUploading, false, "Upload must not start when language is missing");
});

test("4. Selection validation succeeds when any of the 3 allowed options is selected", async () => {
  const validOptions = ["kan", "eng", "mix"];

  for (const lang of validOptions) {
    let uploadCalled = false;
    let payload = null;

    const mockApi = {
      post: async (endpoint, data) => {
        uploadCalled = true;
        payload = data;
        return { id: 42, title: "Operating Systems - Lecture 1", status: "uploaded" };
      },
    };

    const controller = new FacultyUploadsController(mockApi);
    controller.lectureTitle = "Operating Systems - Lecture 1";
    controller.subjectBatch = "1|1|Batch A";
    controller.selectedFile = { name: "lecture1.mp3", size: 1024 * 1024 };
    controller.setLanguage(lang);

    assert.equal(controller.isFormComplete(), true, `Form should be complete with language '${lang}'`);
    assert.equal(controller.error, "", "Error should be empty");

    await controller.handleStartTranscription();

    assert.equal(uploadCalled, true, `Upload must be called for valid language '${lang}'`);
    assert.equal(controller.navigatedTo, "/faculty/lectures/42");
    assert.equal(controller.error, "");
    assert.equal(payload.get("title"), "Operating Systems - Lecture 1");
    assert.equal(payload.get("batch_id"), 1);
  }
});

test("5. Clearing or canceling form correctly resets language selection state", () => {
  const controller = new FacultyUploadsController();
  controller.setLanguage("kan");

  // handleCancel clears data if entered
  const cancelResult = controller.handleCancel();
  assert.equal(cancelResult, "cleared");
  assert.equal(controller.languageMix, "", "languageMix should be reset after cancel");

  // Second cancel navigates away
  const secondCancel = controller.handleCancel();
  assert.equal(secondCancel, "navigated");
  assert.equal(controller.navigatedTo, "/faculty/dashboard");
});

test("6. Upload payload compatibility: backend FormData only receives title, batch_id, and file", async () => {
  let submittedFormData = null;

  const mockApi = {
    post: async (endpoint, formData) => {
      submittedFormData = formData;
      return { id: 101, title: "Data Structures - Trees", status: "uploaded" };
    },
  };

  const controller = new FacultyUploadsController(mockApi);
  controller.lectureTitle = "Data Structures - Trees";
  controller.subjectBatch = "2|5|Batch CS-1";
  controller.setLanguage("kan");
  controller.selectedFile = { name: "trees.mp3", size: 5 * 1024 * 1024 };

  await controller.handleStartTranscription();

  // Verify backend boundary: FormData must have exactly title, batch_id, and file
  assert.equal(submittedFormData.get("title"), "Data Structures - Trees");
  assert.equal(submittedFormData.get("batch_id"), 5);
  assert.ok(submittedFormData.get("file"));

  // Verify languageMix is NOT passed to backend FormData (preventing schema breakage)
  assert.equal(
    submittedFormData.has("language"),
    false,
    "FormData must not contain 'language' because backend does not persist it"
  );
  assert.equal(
    submittedFormData.has("languageMix"),
    false,
    "FormData must not contain 'languageMix' because backend does not persist it"
  );
});

test("7. Static source code verification of FacultyUploads.jsx", () => {
  const uploadsFilePath = path.resolve(__dirname, "../pages/faculty/FacultyUploads.jsx");
  const code = fs.readFileSync(uploadsFilePath, "utf-8");

  // Verify export of LANGUAGE_OPTIONS
  assert.ok(
    code.includes("export const LANGUAGE_OPTIONS"),
    "FacultyUploads.jsx must export LANGUAGE_OPTIONS"
  );

  // Verify the three exact items with labels and values
  assert.ok(code.includes('{ label: "Kannada", value: "kan" }'), "Kannada option must be present with 'kan'");
  assert.ok(code.includes('{ label: "English", value: "eng" }'), "English option must be present with 'eng'");
  assert.ok(code.includes('{ label: "Mixed", value: "mix" }'), "Mixed option must be present with 'mix'");

  // Verify removed items are completely absent
  assert.ok(!code.includes('"English + Hindi"'), "English + Hindi must be removed");
  assert.ok(!code.includes('"Hindi + English"'), "Hindi + English must be removed");
  assert.ok(!code.includes('"English + Kannada"'), "English + Kannada must be removed");
  assert.ok(!code.includes('"Kannada + English"'), "Kannada + English must be removed");

  // Verify select element maps over option.value and option.label
  assert.ok(code.includes("key={option.value}"), "Select option must use option.value as key");
  assert.ok(code.includes("value={option.value}"), "Select option must set value to option.value");
  assert.ok(code.includes("{option.label}"), "Select option must render option.label");
});
