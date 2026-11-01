import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

/**
 * Controller modeling FacultyDashboard data loading & stat formatting logic
 */
class FacultyDashboardController {
  constructor(apiClientMock) {
    this.apiClient = apiClientMock;
    this.recentUploads = [];
    this.isLoading = true;
    this.error = "";
    this.totalCount = 0;
    this.broadcastCount = 0;
    this.dashboardMetrics = null;
    this.isMetricsLoading = true;
  }

  async loadDashboardData() {
    this.isLoading = true;
    this.error = "";
    this.isMetricsLoading = true;

    try {
      const [lecturesRes, metricsRes] = await Promise.allSettled([
        this.apiClient.get("/lectures"),
        this.apiClient.get("/faculty/dashboard-metrics"),
      ]);

      if (lecturesRes.status === "fulfilled" && Array.isArray(lecturesRes.value)) {
        const data = lecturesRes.value;
        this.totalCount = data.length;
        this.broadcastCount = data.filter((l) => l.status === "broadcast").length;
        this.recentUploads = data;
      } else if (lecturesRes.status === "rejected") {
        this.error = lecturesRes.reason?.message || "Failed to load recent lectures.";
      }

      if (metricsRes.status === "fulfilled" && metricsRes.value) {
        this.dashboardMetrics = metricsRes.value;
      } else {
        this.dashboardMetrics = null;
      }
    } finally {
      this.isLoading = false;
      this.isMetricsLoading = false;
    }
  }

  getDashboardStats() {
    const avgQuizScoreDisplay = this.isMetricsLoading
      ? "..."
      : this.dashboardMetrics?.average_quiz_score != null
      ? `${Math.round(this.dashboardMetrics.average_quiz_score)}%`
      : "—";

    const avgSpeakingRateDisplay = this.isMetricsLoading
      ? "..."
      : this.dashboardMetrics?.average_speaking_rate != null
      ? `${Math.round(this.dashboardMetrics.average_speaking_rate)} WPM`
      : "—";

    return [
      {
        id: 1,
        label: "LECTURES UPLOADED",
        value: String(this.dashboardMetrics?.total_lectures ?? this.totalCount),
      },
      {
        id: 2,
        label: "BROADCAST THIS TERM",
        value: String(this.dashboardMetrics?.broadcast_lectures ?? this.broadcastCount),
      },
      {
        id: 3,
        label: "AVG. QUIZ SCORE",
        value: avgQuizScoreDisplay,
      },
      {
        id: 4,
        label: "AVG. SPEAKING RATE",
        value: avgSpeakingRateDisplay,
      },
    ];
  }
}

test("Scenario 1: Pending metrics request displays '...' loading indicator", async () => {
  const mockApi = {
    get: async () => new Promise(() => {}), // never resolves
  };
  const controller = new FacultyDashboardController(mockApi);
  // Before or during load:
  const stats = controller.getDashboardStats();
  assert.equal(stats[2].value, "...");
  assert.equal(stats[3].value, "...");
});

test("Scenario 2: Successful metrics response formats quiz score and WPM accurately", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") {
        return [
          { id: 1, status: "broadcast" },
          { id: 2, status: "uploaded" },
        ];
      }
      if (url === "/faculty/dashboard-metrics") {
        return {
          average_quiz_score: 78.4,
          total_quiz_attempts: 12,
          average_speaking_rate: 145.2,
          lectures_with_speaking_rate: 2,
          total_lectures: 2,
          broadcast_lectures: 1,
        };
      }
      throw new Error(`Unexpected url ${url}`);
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();
  const stats = controller.getDashboardStats();

  assert.equal(stats[0].value, "2"); // Total lectures
  assert.equal(stats[1].value, "1"); // Broadcast lectures
  assert.equal(stats[2].value, "78%"); // Avg Quiz Score rounded
  assert.equal(stats[3].value, "145 WPM"); // Avg Speaking Rate rounded
});

test("Scenario 3: Empty / missing metrics falls back to '—' (no misleading zeroes)", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") return [];
      if (url === "/faculty/dashboard-metrics") {
        return {
          average_quiz_score: null,
          total_quiz_attempts: 0,
          average_speaking_rate: null,
          lectures_with_speaking_rate: 0,
          total_lectures: 0,
          broadcast_lectures: 0,
        };
      }
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();
  const stats = controller.getDashboardStats();

  assert.equal(stats[0].value, "0");
  assert.equal(stats[1].value, "0");
  assert.equal(stats[2].value, "—");
  assert.equal(stats[3].value, "—");
});

test("Scenario 4: Valid zero quiz score displays '0%' (genuine result preserved)", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") return [{ id: 1, status: "broadcast" }];
      if (url === "/faculty/dashboard-metrics") {
        return {
          average_quiz_score: 0.0,
          total_quiz_attempts: 5,
          average_speaking_rate: 130.0,
          lectures_with_speaking_rate: 1,
          total_lectures: 1,
          broadcast_lectures: 1,
        };
      }
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();
  const stats = controller.getDashboardStats();

  assert.equal(stats[2].value, "0%");
  assert.equal(stats[3].value, "130 WPM");
});

test("Scenario 5: Partial metrics handles valid quiz score with null WPM", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") return [{ id: 1, status: "uploaded" }];
      if (url === "/faculty/dashboard-metrics") {
        return {
          average_quiz_score: 92.5,
          total_quiz_attempts: 8,
          average_speaking_rate: null,
          lectures_with_speaking_rate: 0,
          total_lectures: 1,
          broadcast_lectures: 0,
        };
      }
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();
  const stats = controller.getDashboardStats();

  assert.equal(stats[2].value, "93%");
  assert.equal(stats[3].value, "—");
});

test("Scenario 6: Partial metrics handles valid WPM with null quiz score", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") return [{ id: 1, status: "broadcast" }];
      if (url === "/faculty/dashboard-metrics") {
        return {
          average_quiz_score: null,
          total_quiz_attempts: 0,
          average_speaking_rate: 152.8,
          lectures_with_speaking_rate: 1,
          total_lectures: 1,
          broadcast_lectures: 1,
        };
      }
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();
  const stats = controller.getDashboardStats();

  assert.equal(stats[2].value, "—");
  assert.equal(stats[3].value, "153 WPM");
});

test("Scenario 7: Metrics endpoint error does not break lectures display and gracefully shows '—'", async () => {
  const mockApi = {
    get: async (url) => {
      if (url === "/lectures") {
        return [{ id: 10, title: "Operating Systems", status: "broadcast" }];
      }
      if (url === "/faculty/dashboard-metrics") {
        throw new Error("500 Internal Server Error");
      }
    },
  };

  const controller = new FacultyDashboardController(mockApi);
  await controller.loadDashboardData();

  assert.equal(controller.error, "");
  assert.equal(controller.recentUploads.length, 1);
  assert.equal(controller.totalCount, 1);
  assert.equal(controller.broadcastCount, 1);

  const stats = controller.getDashboardStats();
  assert.equal(stats[0].value, "1");
  assert.equal(stats[1].value, "1");
  assert.equal(stats[2].value, "—");
  assert.equal(stats[3].value, "—");
});

test("Scenario 8: Static source code verification of FacultyDashboard.jsx", () => {
  const dashboardPath = path.resolve(__dirname, "../pages/faculty/FacultyDashboard.jsx");
  const content = fs.readFileSync(dashboardPath, "utf-8");

  // Ensure no hardcoded mock metrics exist
  assert.ok(!content.includes('"78%"'), "Should not contain hardcoded 78%");
  assert.ok(!content.includes('"145 WPM"'), "Should not contain hardcoded 145 WPM");

  // Ensure metrics API call exists
  assert.ok(
    content.includes('"/faculty/dashboard-metrics"'),
    "Should invoke /faculty/dashboard-metrics endpoint"
  );

  // Ensure Promise.allSettled is used for resilience
  assert.ok(
    content.includes("Promise.allSettled"),
    "Should use Promise.allSettled to isolate lecture and metrics loading"
  );

  // Ensure fallback to '—'
  assert.ok(
    content.includes('"—"'),
    "Should fallback to '—' when metrics are missing"
  );
});

