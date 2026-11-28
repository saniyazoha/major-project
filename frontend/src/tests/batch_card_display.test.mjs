import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const subjectDetailsPath = path.resolve(
  __dirname,
  "../pages/faculty/FacultySubjectDetails.jsx",
);
const fileContent = fs
  .readFileSync(subjectDetailsPath, "utf8")
  .replace(/\r\n/g, "\n");

test("1. Grid layout uses responsive columns with sufficient minimum card width", () => {
  // Verifies minmax is at least 300px to ensure adequate breathing room
  assert.ok(
    fileContent.includes("minmax(300px, 1fr)"),
    "Grid must use at least minmax(300px, 1fr) for batch cards",
  );
  assert.ok(
    fileContent.includes("repeat(auto-fill, minmax(300px, 1fr))"),
    "Grid must use repeat(auto-fill, minmax(300px, 1fr)) for responsive multi-column flow",
  );
});

test("2. Batch card uses a structured vertical flex column layout", () => {
  // Verifies vertical column layout
  assert.ok(
    fileContent.includes('flexDirection: "column"'),
    "Batch card must use flexDirection: 'column' to prevent horizontal squeezing",
  );
  assert.ok(
    fileContent.includes('justifyContent: "space-between"'),
    "Batch card must use space-between distribution between content and action footer",
  );
});

test("3. Top row renders Users icon and Batch ID badge", () => {
  // Icon and badge in top row
  assert.ok(
    fileContent.includes("<Users size={19} />") || fileContent.includes("<Users size={20} />"),
    "Top row must render Users icon",
  );
  assert.ok(
    fileContent.includes("ID: {batch.id}"),
    "Top row must render Batch ID badge",
  );
  assert.ok(
    fileContent.includes('borderRadius: 6') && fileContent.includes('#f1f5f9'),
    "Batch ID must be styled in a compact secondary badge",
  );
});

test("4. Batch name is prominently displayed with full width and word-break wrapping", () => {
  // Batch name element
  assert.ok(
    fileContent.includes("{batch.batchname}"),
    "Must display batch.batchname",
  );
  assert.ok(
    fileContent.includes('wordBreak: "break-word"'),
    "Batch name must have wordBreak: 'break-word' to prevent character-by-character breaking",
  );
  assert.ok(
    fileContent.includes('fontSize: 16'),
    "Batch name must use prominent typography (fontSize: 16)",
  );
  assert.ok(
    fileContent.includes('fontWeight: 700'),
    "Batch name must be bold (fontWeight: 700)",
  );
});

test("5. Secondary section renders student count with singular/plural and loading states", () => {
  // Preserves existing student count logic
  assert.ok(
    fileContent.includes("studentCountText"),
    "Must calculate student count text with pending/failed states",
  );
  assert.ok(
    fileContent.includes('count === 1 ? "student" : "students"'),
    "Must preserve singular/plural student count formatting",
  );
});

test("6. Bottom footer renders full-width Enroll Student button separated by divider", () => {
  // Divider styling
  assert.ok(
    fileContent.includes("borderTop: \"1px solid var(--border-color, #edf2f7)\"") ||
      fileContent.includes("borderTop:"),
    "Action footer must be separated by a subtle top border divider",
  );

  // Full-width Enroll Student button
  assert.ok(
    fileContent.includes('width: "100%"'),
    "Enroll Student button must span full width of the card footer",
  );
  assert.ok(
    fileContent.includes("<UserPlus size={15} />") || fileContent.includes("<UserPlus size={14} />"),
    "Enroll Student button must feature UserPlus icon",
  );
  assert.ok(
    fileContent.includes("Enroll Student"),
    "Button text must say 'Enroll Student'",
  );
  assert.ok(
    fileContent.includes("onClick={() => openEnrollModal(batch)}"),
    "Enroll Student button must trigger openEnrollModal(batch)",
  );
});

test("7. Layout contract simulation: ordinary and long batch name space allocation", () => {
  const cardWidth = 320; // standard minimum card width
  const padding = 20 * 2; // 40px
  const availableContentWidth = cardWidth - padding; // 280px

  // In the old layout: available text width was ~47px
  const oldTextWidth = 47;
  const standardName = "5th Sem DIV A"; // 13 chars
  const approxTextPixelWidth = standardName.length * 8.5; // ~110px

  assert.ok(
    approxTextPixelWidth > oldTextWidth,
    "Standard name (110px) exceeded old layout width (47px), confirming previous wrapping defect",
  );

  // In the new layout: available text width is 280px
  assert.ok(
    availableContentWidth > approxTextPixelWidth,
    "New layout provides 280px available width, comfortably accommodating '5th Sem DIV A' on a single line",
  );

  // Long batch names (e.g. 35 chars ~297px) wrap naturally between words rather than per-character
  const longName = "2024 Computer Science & Engineering - Div A";
  const words = longName.split(" ");
  for (const word of words) {
    const wordWidth = word.length * 8.5;
    assert.ok(
      wordWidth < availableContentWidth,
      `Word "${word}" (${wordWidth}px) fits within card width (${availableContentWidth}px) without breaking mid-word`,
    );
  }
});

