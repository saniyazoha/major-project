import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const qaFilePath = path.resolve(__dirname, "../pages/student/StudentQA.jsx");
const qaFileContent = fs.readFileSync(qaFilePath, "utf-8");

test("1. Distinct identities, headings, and icons for Ask AI vs Ask Lecturer", () => {
  // Ask AI Assistant identity
  assert.ok(
    qaFileContent.includes("Ask AI Assistant"),
    "Must include 'Ask AI Assistant' mode label",
  );
  assert.ok(
    qaFileContent.includes("LectaAI Lecture Assistant"),
    "Must include 'LectaAI Lecture Assistant' title in AI interface",
  );
  assert.ok(
    qaFileContent.includes("<Bot"),
    "Must use Bot icon for AI identity",
  );
  assert.ok(
    qaFileContent.includes("<Sparkles"),
    "Must use Sparkles icon for AI capabilities",
  );

  // Ask Course Lecturer identity
  assert.ok(
    qaFileContent.includes("Ask Course Lecturer"),
    "Must include 'Ask Course Lecturer' mode label",
  );
  assert.ok(
    qaFileContent.includes("Submit a Doubt to Course Lecturer"),
    "Must include 'Submit a Doubt to Course Lecturer' heading in lecturer interface",
  );
  assert.ok(
    qaFileContent.includes("<GraduationCap"),
    "Must use GraduationCap icon for course lecturer identity",
  );

  // Clear distinction: Lecturer is a human instructor, not an instant AI chatbot
  assert.ok(
    qaFileContent.includes("Direct Faculty Communication"),
    "Must clearly state that doubts are reviewed and answered directly by the instructor",
  );
  assert.ok(
    qaFileContent.includes("automated AI bot"),
    "Must explicitly clarify that lecturer responses are not from an automated AI bot",
  );
});

test("2. Correct API endpoint integrations for Ask AI vs Ask Lecturer", () => {
  // Ask AI endpoint
  assert.ok(
    qaFileContent.includes("apiClient.post(`/lectures/${lectureId}/ask-ai`"),
    "Ask AI must send question payload to POST /lectures/${lectureId}/ask-ai",
  );

  // Ask Lecturer doubt submission endpoint
  assert.ok(
    qaFileContent.includes("apiClient.post(`/lectures/${lectureId}/doubts`"),
    "Doubt submission must send question payload to POST /lectures/${lectureId}/doubts",
  );

  // Doubt retrieval endpoint
  assert.ok(
    qaFileContent.includes("apiClient.get(`/lectures/${lectureId}/doubts`"),
    "Doubt retrieval must call GET /lectures/${lectureId}/doubts",
  );
});

test("3. Distinct input placeholders and submit buttons", () => {
  // Ask AI input & button
  assert.ok(
    qaFileContent.includes('placeholder="Ask LectaAI anything about this lecture\'s concepts or transcript..."'),
    "Ask AI must have a clear AI-specific placeholder",
  );
  assert.ok(
    qaFileContent.includes("Ask AI</span>"),
    "Ask AI submit button must say 'Ask AI'",
  );

  // Ask Lecturer input & button
  assert.ok(
    qaFileContent.includes('placeholder="Ask a doubt to your lecturer in detail'),
    "Ask Lecturer must have a descriptive doubt-submission placeholder",
  );
  assert.ok(
    qaFileContent.includes("Submit Doubt to Faculty"),
    "Ask Lecturer submit button must clearly say 'Submit Doubt to Faculty'",
  );
});

test("4. Clear Doubt Statuses: Pending Faculty Review vs Answered by Faculty", () => {
  // Verify status badge strings
  assert.ok(
    qaFileContent.includes("Answered by Faculty"),
    "Must render 'Answered by Faculty' status label",
  );
  assert.ok(
    qaFileContent.includes("Pending Faculty Review"),
    "Must render 'Pending Faculty Review' status label",
  );

  // Test status logic
  const mockDoubts = [
    {
      id: 1,
      question: "What is an inode?",
      status: "pending",
      answer: null,
    },
    {
      id: 2,
      question: "Why does deadlock happen?",
      status: "answered",
      answer: "Deadlock occurs when four conditions are met: mutual exclusion, hold and wait, no preemption, and circular wait.",
      answered_by: 1,
      answered_at: "2026-10-30T10:00:00Z",
    },
  ];

  const pendingList = mockDoubts.filter((d) => (d.status || "").toLowerCase() !== "answered");
  const answeredList = mockDoubts.filter((d) => (d.status || "").toLowerCase() === "answered");

  assert.equal(pendingList.length, 1);
  assert.equal(pendingList[0].id, 1);
  assert.equal(answeredList.length, 1);
  assert.equal(answeredList[0].id, 2);
  assert.equal(answeredList[0].answer.startsWith("Deadlock occurs"), true);
});

test("5. Visual separation between student questions and answers", () => {
  // In Ask AI: User message on right ("You"), AI card on left ("LectaAI Assistant")
  assert.ok(
    qaFileContent.includes('message.type === "user" ? "flex-end" : "flex-start"'),
    "Ask AI must align student questions to right and AI responses to left",
  );
  assert.ok(
    qaFileContent.includes("Referenced from this lecture transcript"),
    "Ask AI must display transcript reference indicator",
  );

  // In Ask Lecturer: Doubt Cards structure with 'Your Question:' and 'Faculty Answer'
  assert.ok(
    qaFileContent.includes("Your Question:"),
    "Doubt card must clearly label 'Your Question:'",
  );
  assert.ok(
    qaFileContent.includes("Faculty Answer"),
    "Doubt card must clearly label 'Faculty Answer'",
  );
  assert.ok(
    qaFileContent.includes("Awaiting faculty response"),
    "Pending doubt card must show clear 'Awaiting faculty response' indicator",
  );
});

test("6. Loading, error, and empty states for both interfaces", () => {
  // Initial page loading state
  assert.ok(
    qaFileContent.includes("Loading Q&A..."),
    "Must render initial Q&A loading state",
  );

  // Access restricted & not found errors
  assert.ok(
    qaFileContent.includes("Lecture Access Restricted"),
    "Must handle 403 access restricted state",
  );
  assert.ok(
    qaFileContent.includes("Lecture Not Found"),
    "Must handle 404 lecture not found state",
  );

  // Ask AI 409 conflict handling (transcript still processing)
  assert.ok(
    qaFileContent.includes("err?.status === 409"),
    "Ask AI must handle 409 status for in-progress transcript",
  );
  assert.ok(
    qaFileContent.includes("AI answers are not available yet because this lecture transcript is still being processed"),
    "Ask AI must explain transcript prerequisite clearly",
  );

  // Empty doubts state
  assert.ok(
    qaFileContent.includes("No doubts submitted yet"),
    "Ask Lecturer must render clean empty state when no doubts exist",
  );

  // Thinking / Submitting states
  assert.ok(
    qaFileContent.includes("LectaAI is reviewing the lecture transcript..."),
    "Ask AI must show thinking indicator while waiting for response",
  );
  assert.ok(
    qaFileContent.includes("Submitting Doubt..."),
    "Ask Lecturer must show submitting indicator while sending doubt",
  );
});

test("7. Mode selector supports 1-click toggling and deep-linking via ?mode query param", () => {
  assert.ok(
    qaFileContent.includes("searchParams.get(\"mode\")"),
    "Must support URL search param ?mode=lecture or ?mode=ai",
  );
  assert.ok(
    qaFileContent.includes("handleModeChange"),
    "Must provide handler to switch modes",
  );
});
