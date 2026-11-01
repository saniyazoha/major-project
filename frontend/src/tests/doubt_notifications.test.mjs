import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  getSeenDoubtIds,
  markDoubtAsSeen,
  markDoubtsAsSeen,
  isDoubtUnread,
  getUnreadAnsweredDoubts,
} from "../utils/doubtNotifications.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// In-memory mock localStorage for Node test environment
const mockStorage = new Map();
global.localStorage = {
  getItem: (key) => mockStorage.get(key) || null,
  setItem: (key, val) => mockStorage.set(key, String(val)),
  removeItem: (key) => mockStorage.delete(key),
  clear: () => mockStorage.clear(),
};

beforeEach(() => {
  mockStorage.clear();
});

test("1. A newly answered doubt produces an unread notification", () => {
  const studentId = "student_001";
  const answeredDoubt = {
    id: 101,
    lecture_id: 1,
    student_id: 1,
    question: "What is virtual memory?",
    status: "answered",
    answer: "Virtual memory maps virtual addresses to physical frames.",
    answered_by: 5,
    answered_at: "2026-10-30T12:00:00Z",
  };

  const unread = isDoubtUnread(answeredDoubt, studentId);
  assert.equal(unread, true, "Newly answered doubt must be marked as unread for the student");

  const unreadList = getUnreadAnsweredDoubts([answeredDoubt], studentId);
  assert.equal(unreadList.length, 1);
  assert.equal(unreadList[0].id, 101);
});

test("2. A pending doubt does NOT produce a notification", () => {
  const studentId = "student_001";
  const pendingDoubt = {
    id: 102,
    lecture_id: 1,
    student_id: 1,
    question: "When will assignment 2 be due?",
    status: "pending",
    answer: null,
  };

  const unread = isDoubtUnread(pendingDoubt, studentId);
  assert.equal(unread, false, "Pending doubt must NEVER produce an unread notification");

  const unreadList = getUnreadAnsweredDoubts([pendingDoubt], studentId);
  assert.equal(unreadList.length, 0, "Pending doubts must be excluded from unread answered list");
});

test("3. Opening an answered doubt marks it as seen and removes the unread indicator", () => {
  const studentId = "student_001";
  const answeredDoubt = {
    id: 103,
    status: "answered",
    answer: "Merge sort is O(N log N).",
  };

  // Initially unread
  assert.equal(isDoubtUnread(answeredDoubt, studentId), true);

  // Mark as seen
  markDoubtAsSeen(answeredDoubt.id, studentId);

  // Subsequent check must be seen
  const seenSet = getSeenDoubtIds(studentId);
  assert.ok(seenSet.has(103), "Seen set in localStorage must contain doubt ID 103");
  assert.equal(isDoubtUnread(answeredDoubt, studentId), false, "Answered doubt must no longer be unread once marked seen");

  const unreadList = getUnreadAnsweredDoubts([answeredDoubt], studentId);
  assert.equal(unreadList.length, 0);
});

test("4. Previously seen answers do NOT repeatedly notify across sessions", () => {
  const studentId = "student_002";
  const doubtA = { id: 201, status: "answered", answer: "Answer A" };
  const doubtB = { id: 202, status: "answered", answer: "Answer B" };

  markDoubtsAsSeen([201, 202], studentId);

  // Simulate returning to the page
  const seenSet = getSeenDoubtIds(studentId);
  assert.ok(seenSet.has(201));
  assert.ok(seenSet.has(202));

  assert.equal(isDoubtUnread(doubtA, studentId, seenSet), false);
  assert.equal(isDoubtUnread(doubtB, studentId, seenSet), false);

  const unreadList = getUnreadAnsweredDoubts([doubtA, doubtB], studentId);
  assert.equal(unreadList.length, 0, "No notification should be produced for previously seen doubts");
});

test("5. New answers appear dynamically through polling updates", () => {
  const studentId = "student_003";

  // State 1: Doubt is submitted and pending
  const doubtState1 = {
    id: 301,
    status: "pending",
    answer: null,
  };
  assert.equal(isDoubtUnread(doubtState1, studentId), false);

  // State 2: Faculty answers in background and polling response arrives
  const doubtState2 = {
    ...doubtState1,
    status: "answered",
    answer: "A thread is a lightweight process.",
    answered_at: new Date().toISOString(),
  };

  // Polling result is now unread and triggers notification
  assert.equal(isDoubtUnread(doubtState2, studentId), true);
  const unreadList = getUnreadAnsweredDoubts([doubtState2], studentId);
  assert.equal(unreadList.length, 1);
  assert.equal(unreadList[0].id, 301);
});

test("6. Notifications remain strictly isolated between student accounts", () => {
  const student1 = "student_alpha";
  const student2 = "student_beta";

  const sharedDoubt = {
    id: 501,
    status: "answered",
    answer: "Binary search requires sorted arrays.",
  };

  // Student 1 sees and marks the doubt as seen
  markDoubtAsSeen(sharedDoubt.id, student1);
  assert.equal(isDoubtUnread(sharedDoubt, student1), false, "Student 1 has seen the answer");

  // Student 2 has NOT seen it yet -> must remain unread for Student 2
  assert.equal(isDoubtUnread(sharedDoubt, student2), true, "Student 2 must not be affected by Student 1's seen state");
  assert.equal(getSeenDoubtIds(student2).has(501), false, "Student 2's seen set must remain clean");
});

test("7. Static code verification: StudentQA.jsx implements notification banner, badge, and polling", () => {
  const qaFilePath = path.resolve(__dirname, "../pages/student/StudentQA.jsx");
  const content = fs.readFileSync(qaFilePath, "utf-8");

  // In-app notification banner
  assert.ok(
    content.includes("Your lecturer answered your doubt"),
    "StudentQA must render in-app banner 'Your lecturer answered your doubt'",
  );
  assert.ok(
    content.includes("View Answer"),
    "In-app banner must include 'View Answer' button",
  );
  assert.ok(
    content.includes("handleMarkAllSeen") || content.includes("Mark as seen"),
    "In-app banner must support marking all unread answers as seen",
  );

  // Unread badge on Mode Switcher
  assert.ok(
    content.includes("New Answer"),
    "Mode switcher must display 'New Answer' badge on Ask Course Lecturer entry",
  );

  // Periodic polling
  assert.ok(
    content.includes("setInterval"),
    "StudentQA must implement periodic polling with setInterval",
  );
  assert.ok(
    content.includes("clearInterval"),
    "StudentQA must clean up polling timer on unmount",
  );
  assert.ok(
    content.includes("document.hidden"),
    "StudentQA must avoid polling while browser tab is hidden",
  );

  // Silent error recovery for polling
  assert.ok(
    content.includes("console.debug"),
    "Polling must handle network errors silently without breaking UI",
  );
});

test("8. Static code verification: StudentLectureDetails.jsx displays unread badge and banner", () => {
  const detailsFilePath = path.resolve(__dirname, "../pages/student/StudentLectureDetails.jsx");
  const content = fs.readFileSync(detailsFilePath, "utf-8");

  // Notification indicator on Ask tab
  assert.ok(
    content.includes("unreadDoubtsCount"),
    "StudentLectureDetails must calculate unreadDoubtsCount",
  );
  assert.ok(
    content.includes("Your lecturer answered your doubt for this lecture"),
    "StudentLectureDetails must display an in-app banner for answered doubts",
  );
  assert.ok(
    content.includes("View Answer"),
    "Banner in lecture details must provide 'View Answer' navigation shortcut",
  );
});

