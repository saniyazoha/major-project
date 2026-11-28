import { test } from "node:test";
import assert from "node:assert/strict";

// Setup mock browser environment
const storage = new Map();
global.localStorage = {
  getItem: (key) => storage.get(key) || null,
  setItem: (key, val) => storage.set(key, String(val)),
  removeItem: (key) => storage.delete(key),
  clear: () => storage.clear(),
};

const dispatchedEvents = [];
global.window = {
  dispatchEvent: (event) => {
    dispatchedEvents.push(event.type || event);
    return true;
  },
  location: { pathname: "/dashboard", href: "/dashboard" },
};

import { TOKEN_KEY, AUTH_KEYS, clearAuthToken } from "../api/client.js";

/**
 * Encapsulated Session Restoration Controller
 * Mirrors the exact logic in AuthContext.jsx to test state transitions and guards
 */
class SessionRestorationController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.user = null;
    this.isLoading = false;
    this.sessionError = null;
    this.validationRequestId = 0;
    this.isMounted = true;
  }

  async validateSession() {
    const currentToken = localStorage.getItem(TOKEN_KEY);
    const savedUserRaw = localStorage.getItem("lectAIUser");

    if (!currentToken || !savedUserRaw) {
      clearAuthToken();
      if (this.isMounted) {
        this.user = null;
        this.isLoading = false;
        this.sessionError = null;
      }
      return;
    }

    let parsedUser;
    try {
      parsedUser = JSON.parse(savedUserRaw);
    } catch {
      clearAuthToken();
      if (this.isMounted) {
        this.user = null;
        this.isLoading = false;
        this.sessionError = null;
      }
      return;
    }

    const role = parsedUser?.role;
    const verifyEndpoint =
      role === "faculty" ? "/auth/faculty/me" : "/auth/student/me";

    const requestId = ++this.validationRequestId;

    if (this.isMounted) {
      this.isLoading = true;
      this.sessionError = null;
    }

    try {
      const profile = await this.apiClient.get(verifyEndpoint);

      const tokenInStorage = localStorage.getItem(TOKEN_KEY);
      if (
        !this.isMounted ||
        requestId !== this.validationRequestId ||
        !tokenInStorage ||
        tokenInStorage !== currentToken
      ) {
        // Race condition guard (F-01): Drop response
        return;
      }

      const verifiedUser = {
        id: profile.id,
        username: profile.username,
        name: profile.name,
        role: profile.role,
        email: profile.email || null,
        rollno: profile.rollno || null,
      };

      localStorage.setItem("lectAIUser", JSON.stringify(verifiedUser));
      localStorage.setItem("role", verifiedUser.role);
      localStorage.setItem("username", verifiedUser.username);
      localStorage.setItem("isAuthenticated", "true");

      this.user = verifiedUser;
      this.sessionError = null;
    } catch (err) {
      const tokenInStorage = localStorage.getItem(TOKEN_KEY);
      if (
        !this.isMounted ||
        requestId !== this.validationRequestId ||
        (tokenInStorage && tokenInStorage !== currentToken)
      ) {
        return;
      }

      if (err?.status === 401 || err?.status === 403) {
        clearAuthToken();
        this.user = null;
        this.sessionError = null;
        this.isLoading = false;
      } else {
        // F-02: Backend outage / 5xx error
        this.user = null;
        const isNetwork = !err?.status || err?.status === 0;
        this.sessionError = isNetwork
          ? "Unable to reach the authentication server. Please check your network connection."
          : `Authentication server returned error (${err?.status || 500}). Please try again.`;
      }
    } finally {
      if (
        this.isMounted &&
        requestId === this.validationRequestId &&
        localStorage.getItem(TOKEN_KEY) === currentToken
      ) {
        this.isLoading = false;
      }
    }
  }

  logout() {
    this.validationRequestId++;
    clearAuthToken();
    this.user = null;
    this.isLoading = false;
    this.sessionError = null;
  }

  login(newToken, newUserData) {
    this.validationRequestId++;
    localStorage.setItem(TOKEN_KEY, newToken);
    localStorage.setItem("lectAIUser", JSON.stringify(newUserData));
    localStorage.setItem("role", newUserData.role);
    localStorage.setItem("username", newUserData.username);
    localStorage.setItem("isAuthenticated", "true");
    this.user = newUserData;
    this.isLoading = false;
    this.sessionError = null;
  }
}

/**
 * Route Guard Evaluator
 * Mirrors the exact decision tree in ProtectedRoute.jsx
 */
function evaluateProtectedRoute({ user, isAuthenticated, isLoading, sessionError, requiredRole }) {
  const token = localStorage.getItem(TOKEN_KEY);
  const activeRole = user?.role;

  if (isLoading) {
    return { status: "RENDER_LOADING_SPINNER" };
  }

  if (sessionError) {
    return { status: "RENDER_RETRY_ERROR_SCREEN", error: sessionError };
  }

  if (!token || !isAuthenticated || !user) {
    return { status: "NAVIGATE_LOGIN" };
  }

  if (requiredRole && activeRole !== requiredRole) {
    return {
      status: "NAVIGATE_ROLE_DASHBOARD",
      target: activeRole === "faculty" ? "/faculty/dashboard" : "/student/dashboard",
    };
  }

  return { status: "RENDER_CHILDREN" };
}

// ============================================================================
// TESTS
// ============================================================================

test("1. Logout occurring while session validation is in progress drops response", async () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "token-user-a");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student", name: "User A" }));

  let resolveApiCall;
  const pendingPromise = new Promise((resolve) => {
    resolveApiCall = resolve;
  });

  const mockApi = {
    get: async () => pendingPromise,
  };

  const controller = new SessionRestorationController(mockApi);

  // Step 1: Start validation (async)
  const validationPromise = controller.validateSession();
  assert.equal(controller.isLoading, true);

  // Step 2: User logs out while validation is pending in-flight
  controller.logout();
  assert.equal(controller.user, null);
  assert.equal(localStorage.getItem(TOKEN_KEY), null);

  // Step 3: Pending HTTP response arrives (200 OK)
  resolveApiCall({
    id: 1,
    username: "user_a",
    name: "User A",
    role: "student",
  });
  await validationPromise;

  // Step 4: Verify that User A was NOT restored and storage remains empty
  assert.equal(controller.user, null);
  assert.equal(localStorage.getItem(TOKEN_KEY), null);
  assert.equal(localStorage.getItem("lectAIUser"), null);
  assert.equal(controller.sessionError, null);
});

test("2. An old validation response arriving after a new login cannot overwrite new session", async () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "token-user-a");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student", name: "User A" }));

  let resolveOldApiCall;
  const pendingOldPromise = new Promise((resolve) => {
    resolveOldApiCall = resolve;
  });

  const mockApi = {
    get: async () => pendingOldPromise,
  };

  const controller = new SessionRestorationController(mockApi);

  // Step 1: Validation starts for User A
  const oldValidationPromise = controller.validateSession();

  // Step 2: User switches account and logs in as User B
  controller.login("token-user-b", { id: 2, role: "faculty", name: "Dr. B", username: "drb" });
  assert.equal(controller.user.name, "Dr. B");
  assert.equal(localStorage.getItem(TOKEN_KEY), "token-user-b");

  // Step 3: Old validation response for User A arrives
  resolveOldApiCall({
    id: 1,
    username: "user_a",
    name: "User A",
    role: "student",
  });
  await oldValidationPromise;

  // Step 4: Verify User B remains active and User A was rejected
  assert.equal(controller.user.name, "Dr. B");
  assert.equal(controller.user.id, 2);
  assert.equal(localStorage.getItem(TOKEN_KEY), "token-user-b");
  assert.equal(localStorage.getItem("username"), "drb");
});

test("3. Network failure during session validation sets error without wiping token or authenticating", async () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "valid-token-offline");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student", name: "Student" }));

  const networkError = new Error("Failed to fetch");
  networkError.status = 0;

  const mockApi = {
    get: async () => {
      throw networkError;
    },
  };

  const controller = new SessionRestorationController(mockApi);
  await controller.validateSession();

  // F-02 Assertions:
  // 1. User must NOT be treated as authenticated
  assert.equal(controller.user, null);
  assert.equal(controller.isLoading, false);

  // 2. Clear user-friendly error message set
  assert.match(controller.sessionError, /Unable to reach the authentication server/);

  // 3. Token is preserved in localStorage for retrying
  assert.equal(localStorage.getItem(TOKEN_KEY), "valid-token-offline");
  assert.notEqual(localStorage.getItem("lectAIUser"), null);
});

test("4. HTTP 5xx during session validation sets error without wiping token or authenticating", async () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "valid-token-server-down");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "faculty", name: "Faculty" }));

  const serverError = new Error("Internal Server Error");
  serverError.status = 500;

  const mockApi = {
    get: async () => {
      throw serverError;
    },
  };

  const controller = new SessionRestorationController(mockApi);
  await controller.validateSession();

  // F-02 Assertions:
  // 1. User is NOT authenticated
  assert.equal(controller.user, null);
  assert.equal(controller.isLoading, false);

  // 2. Server error recorded
  assert.match(controller.sessionError, /error \(500\)/);

  // 3. Token is preserved for retry
  assert.equal(localStorage.getItem(TOKEN_KEY), "valid-token-server-down");
});

test("5. Protected routes do not render as authenticated using only cached identity", () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "cached-token");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student", name: "Cached Student" }));

  // Case A: While loading, spinner is shown (never children)
  const loadingResult = evaluateProtectedRoute({
    user: null,
    isAuthenticated: false,
    isLoading: true,
    sessionError: null,
    requiredRole: "student",
  });
  assert.equal(loadingResult.status, "RENDER_LOADING_SPINNER");

  // Case B: Backend outage with cached credentials in localStorage
  const outageResult = evaluateProtectedRoute({
    user: null, // NOT verified
    isAuthenticated: false,
    isLoading: false,
    sessionError: "Unable to reach the authentication server.",
    requiredRole: "student",
  });
  // Must render retry screen, NOT children, and NOT redirect
  assert.equal(outageResult.status, "RENDER_RETRY_ERROR_SCREEN");
  assert.match(outageResult.error, /Unable to reach/);

  // Case C: Validation finished successfully
  const successResult = evaluateProtectedRoute({
    user: { id: 1, role: "student", name: "Verified Student" },
    isAuthenticated: true,
    isLoading: false,
    sessionError: null,
    requiredRole: "student",
  });
  assert.equal(successResult.status, "RENDER_CHILDREN");

  // Case D: Role mismatch
  const roleMismatchResult = evaluateProtectedRoute({
    user: { id: 1, role: "student", name: "Verified Student" },
    isAuthenticated: true,
    isLoading: false,
    sessionError: null,
    requiredRole: "faculty",
  });
  assert.equal(roleMismatchResult.status, "NAVIGATE_ROLE_DASHBOARD");
  assert.equal(roleMismatchResult.target, "/student/dashboard");
});

test("6. Invalid or expired tokens trigger complete cleanup on 401/403", async () => {
  localStorage.clear();
  localStorage.setItem(TOKEN_KEY, "expired-token");
  localStorage.setItem("lectAIUser", JSON.stringify({ id: 1, role: "student", name: "Student" }));
  localStorage.setItem("role", "student");
  localStorage.setItem("username", "student01");
  localStorage.setItem("isAuthenticated", "true");

  const authError = new Error("Invalid or expired token");
  authError.status = 401;

  const mockApi = {
    get: async () => {
      throw authError;
    },
  };

  const controller = new SessionRestorationController(mockApi);
  await controller.validateSession();

  // Complete cleanup assertions:
  assert.equal(controller.user, null);
  assert.equal(controller.isLoading, false);
  assert.equal(controller.sessionError, null);

  // All auth keys wiped from localStorage
  assert.equal(localStorage.getItem(TOKEN_KEY), null);
  assert.equal(localStorage.getItem("lectAIUser"), null);
  assert.equal(localStorage.getItem("role"), null);
  assert.equal(localStorage.getItem("username"), null);
  assert.equal(localStorage.getItem("isAuthenticated"), null);

  // Route evaluation after 401 sends directly to login
  const routeResult = evaluateProtectedRoute({
    user: controller.user,
    isAuthenticated: Boolean(controller.user),
    isLoading: controller.isLoading,
    sessionError: controller.sessionError,
    requiredRole: "student",
  });
  assert.equal(routeResult.status, "NAVIGATE_LOGIN");
});
