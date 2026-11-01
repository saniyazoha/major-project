import { test } from "node:test";
import assert from "node:assert/strict";

// Mock localStorage before importing client
const storage = new Map();
global.localStorage = {
  getItem: (key) => storage.get(key) || null,
  setItem: (key, val) => storage.set(key, String(val)),
  removeItem: (key) => storage.delete(key),
  clear: () => storage.clear(),
};
global.window = {
  dispatchEvent: () => true,
  location: { pathname: "/dashboard", href: "/dashboard" },
};

import { TOKEN_KEY, AUTH_KEYS, clearAuthToken } from "../api/client.js";

test("AUTH_KEYS contains all critical session storage keys", () => {
  assert.ok(AUTH_KEYS.includes(TOKEN_KEY));
  assert.ok(AUTH_KEYS.includes("lectAIUser"));
  assert.ok(AUTH_KEYS.includes("isAuthenticated"));
  assert.ok(AUTH_KEYS.includes("role"));
  assert.ok(AUTH_KEYS.includes("username"));
});

test("clearAuthToken removes all authentication keys while preserving unrelated keys", () => {
  // Populate auth keys
  localStorage.setItem(TOKEN_KEY, "test-jwt-token");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student" }));
  localStorage.setItem("isAuthenticated", "true");
  localStorage.setItem("role", "student");
  localStorage.setItem("username", "keerti");

  // Populate unrelated application setting
  localStorage.setItem("savedTheme", "dark");

  // Perform cleanup
  clearAuthToken();

  // All auth keys must be removed
  assert.equal(localStorage.getItem(TOKEN_KEY), null);
  assert.equal(localStorage.getItem("lectAIUser"), null);
  assert.equal(localStorage.getItem("isAuthenticated"), null);
  assert.equal(localStorage.getItem("role"), null);
  assert.equal(localStorage.getItem("username"), null);

  // Unrelated keys preserved
  assert.equal(localStorage.getItem("savedTheme"), "dark");
});

