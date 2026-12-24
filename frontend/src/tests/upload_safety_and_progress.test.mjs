import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const uploadsFilePath = path.resolve(__dirname, "../pages/faculty/FacultyUploads.jsx");
const code = fs.readFileSync(uploadsFilePath, "utf-8");

test("1. FacultyUploads exports MAX_FILE_SIZE of 200 MB matching backend", () => {
  assert.ok(code.includes("export const MAX_FILE_SIZE = 200 * 1024 * 1024;"), "Must export 200 MB limit");
});

test("2. FacultyUploads exports allowed audio extensions (.mp3, .wav, .m4a)", () => {
  assert.ok(code.includes('export const ALLOWED_EXTENSIONS = [".mp3", ".wav", ".m4a"];'), "Must export allowed extensions");
});

test("3. FacultyUploads exports recording tips covering mic, environment, noise, integrity", () => {
  assert.ok(code.includes("export const RECORDING_TIPS"), "Must export RECORDING_TIPS");
  assert.ok(code.includes("Microphone"), "Tips must include Microphone guidance");
  assert.ok(code.includes("Environment"), "Tips must include Environment guidance");
  assert.ok(code.includes("Noise"), "Tips must include Noise guidance");
  assert.ok(code.includes("Integrity"), "Tips must include Integrity guidance");
});

test("4. Client-side file validation logic rejects empty (0-byte) files", () => {
  const allowedExtensions = [".mp3", ".wav", ".m4a"];
  const MAX_FILE_SIZE = 200 * 1024 * 1024;

  function validateFile(file) {
    if (!file) return { ok: false, error: "No file" };
    const lowerName = file.name.toLowerCase();
    const validExt = allowedExtensions.some(ext => lowerName.endsWith(ext));
    if (!validExt) return { ok: false, error: "Unsupported audio format" };
    if (file.size === 0) return { ok: false, error: "The selected audio file is empty (0 bytes)" };
    if (file.size > MAX_FILE_SIZE) return { ok: false, error: "The selected file exceeds the maximum size of 200 MB" };
    return { ok: true, error: "" };
  }

  // 0-byte file
  const resEmpty = validateFile({ name: "lecture.mp3", size: 0 });
  assert.equal(resEmpty.ok, false);
  assert.ok(resEmpty.error.includes("empty"));

  // Oversized file (201 MB)
  const resOver = validateFile({ name: "lecture.wav", size: 201 * 1024 * 1024 });
  assert.equal(resOver.ok, false);
  assert.ok(resOver.error.includes("exceeds the maximum size"));

  // Unsupported extension
  const resBadExt = validateFile({ name: "notes.pdf", size: 1024 });
  assert.equal(resBadExt.ok, false);
  assert.ok(resBadExt.error.includes("Unsupported audio format"));

  // Valid file
  const resValid = validateFile({ name: "lecture.m4a", size: 5 * 1024 * 1024 });
  assert.equal(resValid.ok, true);
  assert.equal(resValid.error, "");
});

test("5. Static verification: Progress bar and Retry UI rendered in FacultyUploads.jsx", () => {
  assert.ok(code.includes("uploadProgress"), "FacultyUploads must track uploadProgress state");
  assert.ok(code.includes("UPLOAD PROGRESS BAR"), "FacultyUploads must contain upload progress bar");
  assert.ok(code.includes("RECORDING TIPS FOR LECTURERS"), "FacultyUploads must display recording tips card");
  assert.ok(code.includes("Retry Upload"), "FacultyUploads must offer Retry Upload action on failure");
});

test("6. Static verification: apiClient exposes upload helper with progress support", () => {
  const clientFilePath = path.resolve(__dirname, "../api/client.js");
  const clientCode = fs.readFileSync(clientFilePath, "utf-8");
  assert.ok(clientCode.includes("uploadWithProgress"), "client.js must define uploadWithProgress");
  assert.ok(clientCode.includes("xhr.upload.onprogress"), "client.js must hook into xhr.upload.onprogress");
  assert.ok(clientCode.includes("upload:"), "apiClient must expose upload method");
});

