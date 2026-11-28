import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Helper to extract functions from KnowledgeGraphView.jsx source
const viewFilePath = path.resolve(__dirname, "../components/knowledge_graph/KnowledgeGraphView.jsx");
const viewSource = fs.readFileSync(viewFilePath, "utf-8");

function extractFunction(name) {
  const regex = new RegExp(`export function ${name}\\([\\s\\S]*?\\n\\}`);
  const match = viewSource.match(regex);
  if (!match) {
    throw new Error(`Function ${name} not found in KnowledgeGraphView.jsx`);
  }
  return new Function(`return (${match[0].replace(`export function ${name}`, `function`)})`)();
}

const truncateLabel = extractFunction("truncateLabel");
const calculateEdgeGeometry = extractFunction("calculateEdgeGeometry");
const computeGraphLayout = extractFunction("computeGraphLayout");
const computeLabelVisibility = extractFunction("computeLabelVisibility");

/**
 * Controller modeling KnowledgeGraphView state, lifecycle, and interactions
 */
class KnowledgeGraphController {
  constructor(apiClientMock = null, subjectId = 1) {
    this.apiClient = apiClientMock;
    this.subjectId = subjectId;
    this.graphData = { nodes: [], edges: [] };
    this.isLoading = true;
    this.error = null;
    this.searchTerm = "";
    this.selectedNodeId = null;
    this.hoveredNodeId = null;
    this.hoveredEdgeId = null;
    this.zoom = 1;
    this.pan = { x: 0, y: 0 };
    this.isDragging = false;
  }

  async fetchGraph() {
    if (!this.subjectId) return;
    try {
      this.isLoading = true;
      this.error = null;
      const res = await this.apiClient.get(`/subjects/${this.subjectId}/graph`);
      if (res && Array.isArray(res.nodes) && Array.isArray(res.edges)) {
        this.graphData = { nodes: res.nodes, edges: res.edges };
      } else {
        this.graphData = { nodes: [], edges: [] };
      }
    } catch (err) {
      this.error = err?.message || "Failed to load knowledge graph";
    } finally {
      this.isLoading = false;
    }
  }

  get layout() {
    return computeGraphLayout(this.graphData.nodes, this.graphData.edges);
  }

  get nodeDegrees() {
    const degs = {};
    (this.graphData.nodes || []).forEach((n) => {
      degs[n.id] = this.layout.nodeMeta[n.id]?.degree || 0;
    });
    return degs;
  }

  get visibleLabelIds() {
    return computeLabelVisibility(
      this.graphData.nodes,
      this.layout.positions,
      this.nodeDegrees,
      {
        selectedNodeId: this.selectedNodeId,
        searchTerm: this.searchTerm,
        hoveredNodeId: this.hoveredNodeId,
        activeFocusNeighbors: this.activeFocusNeighbors,
        zoom: this.zoom,
      }
    );
  }

  get activeFocusNeighbors() {
    const targetId = this.selectedNodeId || this.hoveredNodeId;
    if (!targetId || !this.layout.nodeMeta[targetId]) return null;
    const neighbors = new Set();
    neighbors.add(targetId);
    this.layout.nodeMeta[targetId].connections.forEach((c) => neighbors.add(c.peerId));
    return neighbors;
  }

  get matchingNodes() {
    if (!this.searchTerm.trim()) return this.graphData.nodes;
    const term = this.searchTerm.toLowerCase().trim();
    return this.graphData.nodes.filter(
      (n) => n.label && n.label.toLowerCase().includes(term)
    );
  }

  handleZoomIn() {
    this.zoom = Math.min(2.5, +(this.zoom + 0.2).toFixed(2));
  }

  handleZoomOut() {
    this.zoom = Math.max(0.4, +(this.zoom - 0.2).toFixed(2));
  }

  handleResetView() {
    this.zoom = 1;
    this.pan = { x: 0, y: 0 };
    this.selectedNodeId = null;
    this.searchTerm = "";
  }

  handlePan(dx, dy) {
    this.pan = { x: this.pan.x + dx, y: this.pan.y + dy };
  }

  selectNode(id) {
    this.selectedNodeId = this.selectedNodeId === id ? null : id;
  }

  handleWheel(e) {
    if (
      e.target?.closest?.(".detail-card") ||
      e.target?.closest?.(".detail-connections-scroll") ||
      e.target?.closest?.(".graph-controls") ||
      e.target?.closest?.("button") ||
      e.target?.closest?.("input")
    ) {
      return false; // Wheel event inside drawer or controls ignored for zooming
    }
    if (e.preventDefault) e.preventDefault();
    const zoomDelta = e.deltaY < 0 ? 0.1 : -0.1;
    this.zoom = Math.min(2.5, Math.max(0.4, +(this.zoom + zoomDelta).toFixed(2)));
    return true; // Wheel event on canvas zoomed the graph
  }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

test("1. Truncate label helper avoids label collision while preserving short names", () => {
  assert.equal(truncateLabel("Short"), "Short");
  assert.equal(truncateLabel("Operating System", 16), "Operating System");
  assert.equal(truncateLabel("Very Long Concept Name That Would Collide", 16), "Very Long Conce…");
  assert.equal(truncateLabel("", 10), "");
  assert.equal(truncateLabel(null, 10), "");
});

test("2. Edge geometry calculation shortens lines to touch node perimeters accurately", () => {
  const src = { x: 100, y: 100 };
  const tgt = { x: 200, y: 100 }; // horizontal distance = 100px
  const geom = calculateEdgeGeometry(src, tgt, 18, 18);

  // Line should start at 100 + (18+2) = 120
  assert.equal(geom.startX, 120);
  assert.equal(geom.startY, 100);

  // Line should end at 200 - (18+6) = 176
  assert.equal(geom.endX, 176);
  assert.equal(geom.endY, 100);

  // Midpoint should be (120 + 176) / 2 = 148
  assert.equal(geom.midX, 148);
  assert.equal(geom.midY, 100);
  assert.equal(geom.length, 100);
});

test("3. computeGraphLayout handles empty, 1-node, and 2-node graphs gracefully", () => {
  // Empty
  const emptyRes = computeGraphLayout([], []);
  assert.deepEqual(emptyRes.positions, {});
  assert.deepEqual(emptyRes.nodeMeta, {});

  // 1-node
  const oneNode = [{ id: "n1", label: "Single Node" }];
  const oneRes = computeGraphLayout(oneNode, []);
  assert.equal(oneRes.positions["n1"].x, 480);
  assert.equal(oneRes.positions["n1"].y, 300);
  assert.equal(oneRes.nodeMeta["n1"].degree, 0);

  // 2-nodes
  const twoNodes = [
    { id: "n1", label: "Node A" },
    { id: "n2", label: "Node B" },
  ];
  const twoEdges = [{ id: 1, source: "n1", target: "n2", label: "connects" }];
  const twoRes = computeGraphLayout(twoNodes, twoEdges);
  assert.equal(twoRes.nodeMeta["n1"].degree, 1);
  assert.equal(twoRes.nodeMeta["n2"].degree, 1);
  const dist = Math.abs(twoRes.positions["n1"].x - twoRes.positions["n2"].x);
  assert.ok(dist >= 200, `Distance ${dist} should be at least 200px`);
});

test("4. Multi-node graph layout separates nodes and positions central hub nodes with higher degree", () => {
  const nodes = [
    { id: "os", label: "Operating System" },
    { id: "proc", label: "Process" },
    { id: "thrd", label: "Thread" },
    { id: "sched", label: "Scheduler" },
    { id: "mem", label: "Virtual Memory" },
    { id: "paging", label: "Paging" },
    { id: "lock", label: "Mutex Lock" },
  ];
  const edges = [
    { id: 1, source: "os", target: "proc", label: "manages" },
    { id: 2, source: "proc", target: "thrd", label: "contains" },
    { id: 3, source: "os", target: "sched", label: "employs" },
    { id: 4, source: "sched", target: "proc", label: "schedules" },
    { id: 5, source: "os", target: "mem", label: "allocates" },
    { id: 6, source: "mem", target: "paging", label: "uses" },
    { id: 7, source: "thrd", target: "lock", label: "synchronizes with" },
  ];

  const { positions, nodeMeta } = computeGraphLayout(nodes, edges);

  // Hub node 'os' has degree 3
  assert.equal(nodeMeta["os"].degree, 3);
  assert.ok(nodeMeta["os"].radius >= 22, "Central hub node should have scaled radius >= 22");

  // Minimum distance between any two nodes must prevent overlapping (>= 70px)
  let minDist = Infinity;
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      const p1 = positions[nodes[i].id];
      const p2 = positions[nodes[j].id];
      const d = Math.hypot(p1.x - p2.x, p1.y - p2.y);
      if (d < minDist) minDist = d;
    }
  }
  assert.ok(minDist >= 70, `Expected min distance >= 70px to avoid collisions, got ${minDist}px`);
});

test("5. Dense graph layout (68 concepts, 15 edges) maintains generous node spacing without central clustering", () => {
  const denseNodes = Array.from({ length: 68 }, (_, i) => ({
    id: `concept_${i}`,
    label: `Concept Term ${i} ${i % 3 === 0 ? "Fundamentals" : "Overview"}`,
  }));

  const denseEdges = [];
  for (let i = 0; i < 15; i++) {
    const src = `concept_${i % 8}`;
    const tgt = `concept_${(i * 2 + 1) % 14}`;
    if (src !== tgt) {
      denseEdges.push({ id: i, source: src, target: tgt, label: `rel_${i}` });
    }
  }

  const { positions, nodeMeta, dimensions } = computeGraphLayout(denseNodes, denseEdges);

  // Canvas dimensions should adaptively expand for 68 nodes
  assert.ok(dimensions.width >= 1600, `Expected wide canvas >= 1600, got ${dimensions.width}`);
  assert.ok(dimensions.height >= 1000, `Expected tall canvas >= 1000, got ${dimensions.height}`);

  // Minimum distance between ANY two nodes across all 68 nodes must exceed 75px
  let minDist = Infinity;
  let closestPair = [];
  for (let i = 0; i < denseNodes.length; i++) {
    for (let j = i + 1; j < denseNodes.length; j++) {
      const p1 = positions[denseNodes[i].id];
      const p2 = positions[denseNodes[j].id];
      const d = Math.hypot(p1.x - p2.x, p1.y - p2.y);
      if (d < minDist) {
        minDist = d;
        closestPair = [denseNodes[i].id, denseNodes[j].id];
      }
    }
  }
  assert.ok(
    minDist >= 75,
    `Expected minimum distance >= 75px between any two nodes in 68-concept graph, got ${minDist.toFixed(1)}px between ${closestPair.join(" & ")}`
  );

  // Verify connected nodes are positioned in the inner core and isolated in outer space
  const connectedNodes = denseNodes.filter((n) => (nodeMeta[n.id]?.degree || 0) > 0);
  const isolatedNodes = denseNodes.filter((n) => (nodeMeta[n.id]?.degree || 0) === 0);

  assert.equal(connectedNodes.length + isolatedNodes.length, 68);
  assert.ok(connectedNodes.length >= 8);
  assert.ok(isolatedNodes.length >= 50);
});

test("6. computeLabelVisibility prevents overlapping labels while prioritizing selected and searched concepts", () => {
  const nodes = [
    { id: "c1", label: "Selected Alpha Concept" },
    { id: "c2", label: "Search Matched Beta" },
    { id: "c3", label: "Connected Gamma Concept" },
    { id: "c4", label: "Nearby Isolated Delta" },
  ];
  const positions = {
    c1: { x: 400, y: 300 },
    c2: { x: 500, y: 300 },
    c3: { x: 400, y: 400 },
    c4: { x: 405, y: 405 }, // Intentionally placed in colliding proximity with c3
  };
  const degrees = { c1: 0, c2: 0, c3: 2, c4: 0 };

  const visible = computeLabelVisibility(nodes, positions, degrees, {
    selectedNodeId: "c1",
    searchTerm: "beta",
  });

  // c1 (selected) must be visible
  assert.ok(visible.has("c1"), "Selected node label must be visible");

  // c2 (searched) must be visible
  assert.ok(visible.has("c2"), "Search-matched node label must be visible");

  // c3 (connected degree 2) must be visible
  assert.ok(visible.has("c3"), "Connected node label must be visible");

  // c4 collides with c3 and has degree 0 -> its label should be deferred to hover/select to avoid collision
  assert.equal(visible.has("c4"), false, "Colliding isolated node label must be suppressed to prevent overlap");

  // But if c4 is selected or hovered, it becomes visible immediately!
  const visibleWhenHovered = computeLabelVisibility(nodes, positions, degrees, {
    selectedNodeId: "c1",
    searchTerm: "beta",
    hoveredNodeId: "c4",
  });
  assert.ok(visibleWhenHovered.has("c4"), "Hovered concept label must be visible regardless of proximity");
});

test("7. Scrolling inside the concept-details drawer does NOT zoom the graph", () => {
  const controller = new KnowledgeGraphController();
  controller.zoom = 1.0;

  // Mock wheel event occurring inside the details drawer
  let prevented = false;
  const mockDrawerWheelEvent = {
    deltaY: -100,
    preventDefault: () => { prevented = true; },
    target: {
      closest: (selector) => {
        if (selector === ".detail-card" || selector === ".detail-connections-scroll") {
          return { className: "detail-card" };
        }
        return null;
      },
    },
  };

  const handled = controller.handleWheel(mockDrawerWheelEvent);

  // Assert: Zoom must NOT change, preventDefault must NOT be called
  assert.equal(handled, false, "Wheel event inside detail drawer must NOT be handled as graph zoom");
  assert.equal(controller.zoom, 1.0, "Graph zoom level must remain unchanged when scrolling inside drawer");
  assert.equal(prevented, false, "preventDefault must not be called so browser can scroll the list natively");
});

test("8. Scrolling over the graph canvas zooms the graph smoothly", () => {
  const controller = new KnowledgeGraphController();
  controller.zoom = 1.0;

  // Mock wheel event occurring directly on the SVG canvas
  let prevented = false;
  const mockCanvasWheelEvent = {
    deltaY: -100, // scrolling up -> zoom in
    preventDefault: () => { prevented = true; },
    target: {
      closest: (selector) => null, // Not inside drawer or controls
    },
  };

  const handled = controller.handleWheel(mockCanvasWheelEvent);

  assert.equal(handled, true, "Wheel event on canvas must be handled as graph zoom");
  assert.equal(controller.zoom, 1.1, "Graph zoom should increase from 1.0 to 1.1");
  assert.equal(prevented, true, "Canvas wheel event should call preventDefault");
});

test("9. API integration, data loading, and error recovery", async () => {
  let callCount = 0;
  const mockApi = {
    get: async () => {
      callCount++;
      if (callCount === 1) throw new Error("Network timeout");
      return {
        subject_id: 1,
        nodes: [{ id: "c1", label: "Concept 1" }, { id: "c2", label: "Concept 2" }],
        edges: [{ id: 10, source: "c1", target: "c2", label: "relates to" }],
      };
    },
  };

  const controller = new KnowledgeGraphController(mockApi, 1);
  await controller.fetchGraph();
  assert.equal(controller.isLoading, false);
  assert.equal(controller.error, "Network timeout");

  await controller.fetchGraph();
  assert.equal(controller.isLoading, false);
  assert.equal(controller.error, null);
  assert.equal(controller.graphData.nodes.length, 2);
  assert.equal(controller.graphData.edges.length, 1);
});

test("10. Node selection, 1-hop focus neighborhood, and detail drawer interactions", async () => {
  const mockApi = {
    get: async () => ({
      subject_id: 1,
      nodes: [
        { id: "os", label: "Operating System" },
        { id: "proc", label: "Process" },
        { id: "iso", label: "Isolated Concept" },
      ],
      edges: [{ id: 1, source: "os", target: "proc", label: "manages" }],
    }),
  };

  const controller = new KnowledgeGraphController(mockApi, 1);
  await controller.fetchGraph();

  controller.selectNode("os");
  assert.equal(controller.selectedNodeId, "os");

  const focusNeighbors = controller.activeFocusNeighbors;
  assert.ok(focusNeighbors.has("os"));
  assert.ok(focusNeighbors.has("proc"));
  assert.equal(focusNeighbors.has("iso"), false);

  // Toggle off
  controller.selectNode("os");
  assert.equal(controller.selectedNodeId, null);
  assert.equal(controller.activeFocusNeighbors, null);
});

test("11. Zoom and pan navigation controls and reset view", () => {
  const controller = new KnowledgeGraphController();

  assert.equal(controller.zoom, 1);
  assert.deepEqual(controller.pan, { x: 0, y: 0 });

  controller.handleZoomIn();
  assert.equal(controller.zoom, 1.2);

  controller.handleZoomOut();
  assert.equal(controller.zoom, 1.0);

  controller.handlePan(60, -40);
  assert.deepEqual(controller.pan, { x: 60, y: -40 });

  controller.selectNode("test");
  controller.searchTerm = "term";
  controller.handleResetView();
  assert.equal(controller.zoom, 1);
  assert.deepEqual(controller.pan, { x: 0, y: 0 });
  assert.equal(controller.selectedNodeId, null);
  assert.equal(controller.searchTerm, "");
});

test("12. Search filter matches concepts accurately and prioritizes their visibility", async () => {
  const mockApi = {
    get: async () => ({
      subject_id: 1,
      nodes: [
        { id: "1", label: "Virtual Memory" },
        { id: "2", label: "Physical Memory" },
        { id: "3", label: "Process Control Block" },
      ],
      edges: [],
    }),
  };

  const controller = new KnowledgeGraphController(mockApi, 1);
  await controller.fetchGraph();

  controller.searchTerm = "memory";
  assert.equal(controller.matchingNodes.length, 2);

  const visibleIds = controller.visibleLabelIds;
  assert.ok(visibleIds.has("1"), "Matching node '1' must have visible label");
  assert.ok(visibleIds.has("2"), "Matching node '2' must have visible label");
});

test("13. Static source code verification of KnowledgeGraphView.jsx", () => {
  assert.ok(viewSource.includes("computeGraphLayout"), "Must export computeGraphLayout");
  assert.ok(viewSource.includes("computeLabelVisibility"), "Must export computeLabelVisibility");
  assert.ok(viewSource.includes("truncateLabel"), "Must export truncateLabel");
  assert.ok(viewSource.includes("calculateEdgeGeometry"), "Must export calculateEdgeGeometry");
  assert.ok(viewSource.includes("detail-card"), "Must include floating detail card");
  assert.ok(viewSource.includes("e.stopPropagation()"), "Must stop propagation on detail drawer to isolate scrolling");
  assert.ok(viewSource.includes("e.target.closest(\".detail-card\")"), "Must guard wheel zoom against detail card");
});
