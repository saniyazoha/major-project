import { test } from "node:test";
import assert from "node:assert/strict";
import { formatDisplayName, getUserInitials } from "./helpers.js";

test("formatDisplayName title-cases single and multi-word names", () => {
  assert.equal(formatDisplayName("keerti"), "Keerti");
  assert.equal(formatDisplayName("demofaculty"), "Demofaculty");
  assert.equal(formatDisplayName("dr. alan turing"), "Dr. Alan Turing");
  assert.equal(formatDisplayName("  ada  lovelace  "), "Ada Lovelace");
  assert.equal(formatDisplayName("", "Default"), "Default");
  assert.equal(formatDisplayName(null, "Student"), "Student");
});

test("getUserInitials returns correct two-letter initials", () => {
  assert.equal(getUserInitials({ name: "keerti" }, "student"), "KE");
  assert.equal(getUserInitials({ name: "Dr. Alan Turing" }, "faculty"), "DA");
  assert.equal(getUserInitials({ name: "Ada Lovelace" }, "student"), "AL");
  assert.equal(getUserInitials({ username: "demofaculty" }, "faculty"), "DE");
  assert.equal(getUserInitials({ username: "x" }, "student"), "X");
  assert.equal(getUserInitials(null, "faculty"), "FC");
  assert.equal(getUserInitials(null, "student"), "ST");
});

