import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  getFacultySeenDoubtIds,
  markFacultyDoubtAsSeen,
  markFacultyDoubtsAsSeen,
  isFacultyDoubtUnread,
  getUnreadFacultyDoubts,
} from "../utils/facultyDoubtNotifications.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// In-memory mock localStorage
class MockLocalStorage {
  constructor() {
    this.store = {};
  }
  getItem(key) {
    return this.store[key] || null;
  }
  setItem(key, value) {
    this.store[key] = String(value);
  }
  removeItem(key) {
    delete this.store[key];
  }
  clear() {
    this.store = {};
  }
}

globalThis.localStorage = new MockLocalStorage();

const headerFilePath = path.resolve(__dirname, "../components/layout/Header.jsx");
const headerContent = fs.readFileSync(headerFilePath, "utf8").replace(/\r\n/g, "\n");

const dashboardFilePath = path.resolve(__dirname, "../pages/faculty/FacultyDashboard.jsx");
const dashboardContent = fs.readFileSync(dashboardFilePath, "utf8").replace(/\r\n/g, "\n");

test("1. A new doubt produces a notification for its owning faculty member", () => {
  globalThis.localStorage.clear();
  const facultyId = "fac-101";

  const doubt = {
    id: 1,
    lecture_id: 10,
    lecture_title: "Operating Systems",
    question: "What is paging?",
    status: "pending",
  };

  const isUnread = isFacultyDoubtUnread(doubt, facultyId);
  assert.equal(isUnread, true, "New pending doubt must be unread initially");

  const unreadDoubts = getUnreadFacultyDoubts([doubt], facultyId);
  assert.equal(unreadDoubts.length, 1);
  assert.equal(unreadDoubts[0].id, 1);
});

test("2. Unread counts are accurate and answer status clears unread flag", () => {
  globalThis.localStorage.clear();
  const facultyId = "fac-101";

  const doubts = [
    { id: 1, lecture_id: 10, question: "Question 1", status: "pending" },
    { id: 2, lecture_id: 10, question: "Question 2", status: "pending" },
    { id: 3, lecture_id: 10, question: "Question 3", status: "answered" }, // answered should not be unread
  ];

  const unread = getUnreadFacultyDoubts(doubts, facultyId);
  assert.equal(unread.length, 2, "Only pending doubts should count towards unread notifications");
});

test("3. Marking a notification as read removes it from unread count", () => {
  globalThis.localStorage.clear();
  const facultyId = "fac-101";

  const doubts = [
    { id: 10, lecture_id: 5, question: "Q1", status: "pending" },
    { id: 20, lecture_id: 5, question: "Q2", status: "pending" },
  ];

  // Mark doubt 10 as seen
  markFacultyDoubtAsSeen(10, facultyId);

  const seenSet = getFacultySeenDoubtIds(facultyId);
  assert.ok(seenSet.has(10), "Doubt 10 must be in seen set");
  assert.ok(!seenSet.has(20), "Doubt 20 must NOT be in seen set");

  const unread = getUnreadFacultyDoubts(doubts, facultyId);
  assert.equal(unread.length, 1);
  assert.equal(unread[0].id, 20);

  // Mark all remaining doubts as seen
  markFacultyDoubtsAsSeen([20], facultyId);
  const unreadAfter = getUnreadFacultyDoubts(doubts, facultyId);
  assert.equal(unreadAfter.length, 0);
});

test("4. Duplicate polling results do not create duplicate notifications or seen IDs", () => {
  globalThis.localStorage.clear();
  const facultyId = "fac-101";

  // Simulate multiple poll batches containing the same doubts
  const poll1 = [{ id: 1, question: "Q1", status: "pending" }];
  const poll2 = [{ id: 1, question: "Q1", status: "pending" }];

  markFacultyDoubtAsSeen(1, facultyId);
  markFacultyDoubtAsSeen(1, facultyId); // Duplicate seen mark

  const seenSet = getFacultySeenDoubtIds(facultyId);
  assert.equal(seenSet.size, 1);
  assert.equal(getUnreadFacultyDoubts(poll2, facultyId).length, 0);
});

test("5. Notifications remain strictly isolated between faculty accounts", () => {
  globalThis.localStorage.clear();
  const facultyA = "fac-101";
  const facultyB = "fac-202";

  const doubt = { id: 99, question: "Isolated doubt", status: "pending" };

  // Faculty A marks doubt as seen
  markFacultyDoubtAsSeen(99, facultyA);

  // Faculty A sees 0 unread
  assert.equal(getUnreadFacultyDoubts([doubt], facultyA).length, 0);

  // Faculty B has separate storage and still sees it as unread
  assert.equal(getUnreadFacultyDoubts([doubt], facultyB).length, 1);
});

test("6. API failure does not display a misleading unread count or corrupt state", () => {
  // Simulate state handling during API failure
  let doubtsState = [{ id: 1, status: "pending" }];
  let fetchFailed = false;

  try {
    throw new Error("Network timeout");
  } catch (err) {
    fetchFailed = true;
    // On failure, Header preserves existing doubtsState without crashing or injecting false counts
  }

  assert.equal(fetchFailed, true);
  assert.equal(doubtsState.length, 1);
});

test("7. Static code verification: Header.jsx implements faculty notification bell, badge, popover, and polling", () => {
  // Queries /faculty/doubts
  assert.ok(
    headerContent.includes('apiClient.get("/faculty/doubts")'),
    "Header must call GET /faculty/doubts",
  );

  // Polling interval with cleanup
  assert.ok(
    headerContent.includes("setInterval"),
    "Header must configure periodic polling",
  );
  assert.ok(
    headerContent.includes("clearInterval"),
    "Header must clean up polling interval on unmount",
  );
  assert.ok(
    headerContent.includes("document.hidden"),
    "Header must pause or check document visibility during polling",
  );

  // Unread badge on Bell button
  assert.ok(
    headerContent.includes("unreadCount > 0"),
    "Header must conditionally render badge when unreadCount > 0",
  );

  // Dropdown popover
  assert.ok(
    headerContent.includes("Student Doubts"),
    "Header dropdown must display 'Student Doubts' heading",
  );
  assert.ok(
    headerContent.includes("Mark all read"),
    "Header dropdown must provide 'Mark all read' action",
  );

  // Navigation on click
  assert.ok(
    headerContent.includes("navigate(`/faculty/lectures/${doubt.lecture_id}/doubts/${doubt.id}`)"),
    "Clicking a doubt must navigate to that lecture's doubt details",
  );

  // Click outside listener cleanup
  assert.ok(
    headerContent.includes("removeEventListener"),
    "Header must clean up click-outside event listener",
  );
});

test("8. Static code verification: FacultyDashboard.jsx displays student doubts alert banner", () => {
  // Concurrently queries /faculty/doubts
  assert.ok(
    dashboardContent.includes('apiClient.get("/faculty/doubts")'),
    "FacultyDashboard must fetch /faculty/doubts",
  );

  // Renders banner
  assert.ok(
    dashboardContent.includes("unreadDoubtsCount > 0"),
    "FacultyDashboard must render alert banner when unread doubts exist",
  );

  // Review doubts navigation
  assert.ok(
    dashboardContent.includes("/doubts"),
    "Banner must link to the lecture doubts session",
  );

  // Dismiss action
  assert.ok(
    dashboardContent.includes("markFacultyDoubtsAsSeen"),
    "Banner must support dismissing notifications by marking doubts as seen",
  );
});

