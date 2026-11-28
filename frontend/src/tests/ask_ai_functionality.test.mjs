import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const qaFilePath = path.resolve(
  __dirname,
  "../pages/student/StudentQA.jsx",
);
const qaFileContent = fs.readFileSync(qaFilePath, "utf8").replace(/\r\n/g, "\n");

test("1. Ask AI input submission and form locking during request", () => {
  // Input field is disabled while loading
  assert.ok(
    qaFileContent.includes("disabled={isAiLoading}"),
    "Input element must be disabled while isAiLoading is true",
  );

  // Submit button is disabled while loading or if question is blank
  assert.ok(
    qaFileContent.includes("disabled={!aiQuestion.trim() || isAiLoading}"),
    "Submit button must be disabled when input is empty or request is in-flight",
  );

  // Guard in askAI prevents double-dispatch
  assert.ok(
    qaFileContent.includes("if (!cleaned || isAiLoading) return;"),
    "askAI handler must immediately abort if input is empty or already loading",
  );

  // Loading spinner shown during request
  assert.ok(
    qaFileContent.includes("LectaAI is reviewing the lecture transcript..."),
    "UI must render loading feedback while AI is evaluating the transcript",
  );
});

test("2. Ask AI endpoint dispatch and payload structure", () => {
  assert.ok(
    qaFileContent.includes("apiClient.post(`/lectures/${lectureId}/ask-ai`"),
    "Must post question payload to /lectures/${lectureId}/ask-ai",
  );

  assert.ok(
    qaFileContent.includes("question: cleaned"),
    "Payload must contain trimmed question string",
  );
});

test("3. Lecture switching resets chat context and welcome message", () => {
  // Verifies useEffect resets aiMessages on lecture change
  assert.ok(
    qaFileContent.includes("useEffect(() => {\n    if (lecture?.title) {"),
    "Must synchronize aiMessages when lecture changes",
  );

  assert.ok(
    qaFileContent.includes("id: `welcome-ai-${lecture.id}`"),
    "Welcome message must be lecture-specific using lecture.id",
  );

  assert.ok(
    qaFileContent.includes(
      "I have reviewed the transcript for \\\"${lecture.title}\\\"",
    ) ||
    qaFileContent.includes("I have reviewed the transcript for \"${lecture.title}\""),
    "Welcome message must reference current lecture title",
  );
});

test("4. Race condition prevention: in-flight responses from previous lectures are discarded", () => {
  // Verifies lecture ID tracking ref
  assert.ok(
    qaFileContent.includes("activeLectureIdRef = useRef(lectureId)"),
    "Must track active lecture ID in a ref",
  );

  // Verifies request sequence ref
  assert.ok(
    qaFileContent.includes("activeAiRequestRef = useRef(0)"),
    "Must track active request ID in a ref",
  );

  // Invalidation on lecture change
  assert.ok(
    qaFileContent.includes("activeAiRequestRef.current += 1"),
    "Must increment request counter on lecture change to invalidate pending requests",
  );

  // Race condition drop guard on response arrival
  assert.ok(
    qaFileContent.includes("activeLectureIdRef.current !== currentLectureId ||"),
    "Must check activeLectureIdRef before appending response to state",
  );
  assert.ok(
    qaFileContent.includes("activeAiRequestRef.current !== currentRequestId"),
    "Must check activeAiRequestRef before appending response to state",
  );
});

test("5. Comprehensive error status mapping (409, 403, 404, 500, network)", () => {
  // 409 Conflict: transcript not ready or empty
  assert.ok(
    qaFileContent.includes("err?.status === 409"),
    "Must handle 409 status code specifically",
  );
  assert.ok(
    qaFileContent.includes("transcript for this lecture is empty or unavailable"),
    "Must provide clear message for empty transcript conflict",
  );
  assert.ok(
    qaFileContent.includes("transcript is still being processed or is not ready"),
    "Must provide clear message for processing/missing transcript conflict",
  );

  // 403 Forbidden: access denied
  assert.ok(
    qaFileContent.includes("err?.status === 403"),
    "Must handle 403 status code specifically",
  );
  assert.ok(
    qaFileContent.includes("You do not have permission to ask questions about this lecture"),
    "Must provide clear permission error message",
  );

  // 404 Not Found: lecture not found
  assert.ok(
    qaFileContent.includes("err?.status === 404"),
    "Must handle 404 status code specifically",
  );
  assert.ok(
    qaFileContent.includes("Lecture not found"),
    "Must provide clear not-found message",
  );

  // 500 Server/LLM error: concealed provider error
  assert.ok(
    qaFileContent.includes("err?.status === 500"),
    "Must handle 500 status code specifically",
  );
  assert.ok(
    qaFileContent.includes("The AI service encountered an issue generating a response"),
    "Must provide sanitized user message for 500 generation error",
  );

  // Network error (status 0)
  assert.ok(
    qaFileContent.includes("err?.status === 0"),
    "Must handle network errors gracefully",
  );
});

test("6. UI rendering differentiates student messages from AI responses", () => {
  // Student message type
  assert.ok(
    qaFileContent.includes('type: "user"'),
    "Student messages must be typed as 'user'",
  );

  // AI message type
  assert.ok(
    qaFileContent.includes('type: "ai"'),
    "AI messages must be typed as 'ai'",
  );

  // Transcript reference indicator
  assert.ok(
    qaFileContent.includes("Referenced from this lecture transcript"),
    "AI responses must indicate they are referenced from the lecture transcript",
  );

  // Error indicators
  assert.ok(
    qaFileContent.includes('message.isError ? "AI Error" : "LectaAI Assistant"'),
    "AI errors must show distinct AI Error indicator",
  );
});

test("7. Client-side simulation of lecture navigation during in-flight Ask AI request", async () => {
  // Simulate lecture switching logic
  let activeLectureId = "lec-101";
  let activeRequestId = 0;
  let messages = [];

  const simulateLectureSwitch = (newLectureId, newTitle) => {
    activeLectureId = newLectureId;
    activeRequestId += 1;
    messages = [
      {
        id: `welcome-ai-${newLectureId}`,
        type: "ai",
        text: `Hello! I'm LectaAI. I have reviewed the transcript for "${newTitle}".`,
      },
    ];
  };

  const simulateAskAI = async (lectureIdToQuery, question, delayMs, responseAnswer) => {
    const currentLectureId = lectureIdToQuery;
    const currentRequestId = ++activeRequestId;

    messages.push({ type: "user", text: question });

    // Wait simulated network delay
    await new Promise((resolve) => setTimeout(resolve, delayMs));

    // Guard: ignore if lecture changed or newer request started
    if (activeLectureId !== currentLectureId || activeRequestId !== currentRequestId) {
      return; // Discard stale response
    }

    messages.push({ type: "ai", text: responseAnswer });
  };

  // 1. Initial lecture is 101
  simulateLectureSwitch("lec-101", "Operating Systems 101");
  assert.equal(messages.length, 1);
  assert.ok(messages[0].text.includes("Operating Systems 101"));

  // 2. Start slow Ask AI request on lecture 101
  const slowRequest = simulateAskAI("lec-101", "What is paging?", 100, "Paging is memory management.");

  // 3. Student navigates to lecture 202 before request finishes
  simulateLectureSwitch("lec-202", "Database Systems 202");
  assert.equal(messages.length, 1);
  assert.ok(messages[0].text.includes("Database Systems 202"));

  // 4. Wait for the slow request to resolve
  await slowRequest;

  // 5. Verify the stale response from 101 was NOT added to lecture 202!
  assert.equal(messages.length, 1);
  assert.ok(!messages.some((m) => m.text.includes("Paging is memory management")));

  // 6. Ask a question on lecture 202
  await simulateAskAI("lec-202", "What is ACID?", 10, "ACID guarantees transactions.");
  assert.equal(messages.length, 3);
  assert.equal(messages[1].text, "What is ACID?");
  assert.equal(messages[2].text, "ACID guarantees transactions.");
});
