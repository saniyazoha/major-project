import React, { useEffect, useState, useMemo, useRef, useCallback } from "react";
import {
  GitFork,
  Loader2,
  RefreshCw,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Maximize2,
  Search,
  X,
  ArrowRight,
  ArrowLeft,
  Layers,
} from "lucide-react";
import { apiClient } from "../../api/client";

/**
 * Truncate long labels with ellipsis to avoid text collisions
 */
export function truncateLabel(text, maxLength = 16) {
  if (!text) return "";
  if (text.length <= maxLength) return text;
  return `${text.slice(0, maxLength - 1)}…`;
}

/**
 * Computes shortened line segment connecting node perimeters rather than centers,
 * preventing arrowheads from being swallowed by circles
 */
export function calculateEdgeGeometry(srcPos, tgtPos, srcRadius = 18, tgtRadius = 18) {
  if (!srcPos || !tgtPos) {
    return { startX: 0, startY: 0, endX: 0, endY: 0, midX: 0, midY: 0, length: 0 };
  }

  const dx = tgtPos.x - srcPos.x;
  const dy = tgtPos.y - srcPos.y;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;

  const startX = srcPos.x + ux * (srcRadius + 2);
  const startY = srcPos.y + uy * (srcRadius + 2);
  const endX = tgtPos.x - ux * (tgtRadius + 6);
  const endY = tgtPos.y - uy * (tgtRadius + 6);

  return {
    startX,
    startY,
    endX,
    endY,
    midX: (startX + endX) / 2,
    midY: (startY + endY) / 2,
    length: len,
  };
}

/**
 * Deterministic organic layout that partitions connected network hubs from isolated concepts
 * Uses generous adaptive coordinate space and golden-angle phyllotaxis / force relaxation
 * to ensure all concepts (including dense 68+ node graphs) remain well-spaced and readable.
 */
export function computeGraphLayout(nodes = [], edges = [], options = {}) {
  const total = nodes ? nodes.length : 0;
  if (!nodes || total === 0) {
    return { positions: {}, nodeMeta: {}, dimensions: { width: 960, height: 600 } };
  }

  // Dynamic canvas dimensions: expand space so dense graphs (like 68 nodes) have abundant room
  const width = options.width || (total > 35 ? 1900 : total > 15 ? 1300 : 960);
  const height = options.height || (total > 35 ? 1200 : total > 15 ? 850 : 600);
  const centerX = width / 2;
  const centerY = height / 2;

  // 1. Calculate degrees & connection references
  const degrees = {};
  const connections = {};
  nodes.forEach((n) => {
    degrees[n.id] = 0;
    connections[n.id] = [];
  });

  edges.forEach((e) => {
    if (degrees[e.source] !== undefined) {
      degrees[e.source] += 1;
      connections[e.source].push({
        type: "out",
        peerId: e.target,
        label: e.label,
        edgeId: e.id,
      });
    }
    if (degrees[e.target] !== undefined) {
      degrees[e.target] += 1;
      connections[e.target].push({
        type: "in",
        peerId: e.source,
        label: e.label,
        edgeId: e.id,
      });
    }
  });

  const connectedNodes = nodes.filter((n) => degrees[n.id] > 0);
  const isolatedNodes = nodes.filter((n) => degrees[n.id] === 0);
  const positions = {};

  if (total === 1) {
    positions[nodes[0].id] = { x: centerX, y: centerY };
  } else if (total === 2) {
    positions[nodes[0].id] = { x: centerX - 160, y: centerY };
    positions[nodes[1].id] = { x: centerX + 160, y: centerY };
  } else {
    // 2. Position connected network nodes in central region
    if (connectedNodes.length > 0) {
      // Sort by degree descending
      connectedNodes.sort((a, b) => (degrees[b.id] || 0) - (degrees[a.id] || 0));
      const connRadius = Math.min(width, height) * 0.18;

      connectedNodes.forEach((node, idx) => {
        const angle = (2 * Math.PI * idx) / connectedNodes.length;
        positions[node.id] = {
          x: centerX + connRadius * Math.cos(angle),
          y: centerY + connRadius * Math.sin(angle),
        };
      });

      // Relaxation for connected concepts with spring attraction along edges
      const iterCount = 65;
      const kRep = 24000;
      const kSpring = 0.045;
      const idealEdgeLen = 160;

      const maxConnRadius = Math.min(width, height) * 0.22;

      for (let iter = 0; iter < iterCount; iter++) {
        const forces = {};
        connectedNodes.forEach((n) => {
          forces[n.id] = { fx: 0, fy: 0 };
        });

        for (let i = 0; i < connectedNodes.length; i++) {
          const idA = connectedNodes[i].id;
          const posA = positions[idA];
          for (let j = i + 1; j < connectedNodes.length; j++) {
            const idB = connectedNodes[j].id;
            const posB = positions[idB];
            const dx = posB.x - posA.x;
            const dy = posB.y - posA.y;
            const distSq = dx * dx + dy * dy;
            const dist = Math.sqrt(distSq) || 0.1;
            let repForce = kRep / (distSq + 100);
            if (dist < 95) repForce *= 2.6;
            const fx = (dx / dist) * repForce;
            const fy = (dy / dist) * repForce;
            forces[idA].fx -= fx;
            forces[idA].fy -= fy;
            forces[idB].fx += fx;
            forces[idB].fy += fy;
          }
        }

        edges.forEach((edge) => {
          const posA = positions[edge.source];
          const posB = positions[edge.target];
          if (!posA || !posB) return;
          const dx = posB.x - posA.x;
          const dy = posB.y - posA.y;
          const dist = Math.sqrt(dx * dx + dy * dy) || 0.1;
          const displacement = dist - idealEdgeLen;
          const springForce = displacement * kSpring;
          const fx = (dx / dist) * springForce;
          const fy = (dy / dist) * springForce;
          forces[edge.source].fx += fx;
          forces[edge.source].fy += fy;
          forces[edge.target].fx -= fx;
          forces[edge.target].fy -= fy;
        });

        const cooling = 1 - iter / iterCount;
        connectedNodes.forEach((n) => {
          const pos = positions[n.id];
          const f = forces[n.id];
          // Gentle center gravity
          f.fx += (centerX - pos.x) * 0.025;
          f.fy += (centerY - pos.y) * 0.025;
          pos.x += Math.max(-20, Math.min(20, f.fx * 0.5 * cooling));
          pos.y += Math.max(-20, Math.min(20, f.fy * 0.5 * cooling));

          // Clamp radial distance to ensure connected network stays inside central zone
          const dX = pos.x - centerX;
          const dY = pos.y - centerY;
          const rDist = Math.hypot(dX, dY);
          if (rDist > maxConnRadius) {
            pos.x = centerX + (dX / rDist) * maxConnRadius;
            pos.y = centerY + (dY / rDist) * maxConnRadius;
          }
        });
      }
    }

    // 3. Position isolated concepts in an expansive outer orbital zone using golden-angle phyllotaxis
    if (isolatedNodes.length > 0) {
      const innerClearance = connectedNodes.length > 0 ? (Math.min(width, height) * 0.22 + 95) : 120;
      // Step scaling ensures outer concepts maintain generous ~90-110px clearance
      const stepC = total > 35 ? 36 : 32;

      isolatedNodes.forEach((node, i) => {
        const r = innerClearance + Math.sqrt(i + 1) * stepC;
        // Golden angle in radians: ~137.507764 degrees
        const theta = (i + 1) * 2.39996323;

        positions[node.id] = {
          x: centerX + r * Math.cos(theta),
          y: centerY + r * Math.sin(theta),
        };
      });
    }
  }

  // 4. Assemble metadata (degree, scaled radius, connections)
  const nodeMeta = {};
  nodes.forEach((n) => {
    const deg = degrees[n.id] || 0;
    const radius = Math.min(26, Math.max(18, 18 + deg * 1.8));
    nodeMeta[n.id] = {
      ...n,
      degree: deg,
      radius,
      connections: connections[n.id] || [],
    };
  });

  return { positions, nodeMeta, dimensions: { width, height } };
}

/**
 * Priority-driven collision-free label visibility calculator.
 * Ensures selected, searched, hovered, and connected concepts always display labels,
 * while eliminating text overlaps in dense graph regions.
 */
export function computeLabelVisibility(nodes = [], positions = {}, degrees = {}, options = {}) {
  const {
    selectedNodeId = null,
    searchTerm = "",
    hoveredNodeId = null,
    activeFocusNeighbors = null,
  } = options;

  const visibleLabels = new Set();
  const placedBoxes = [];
  const term = searchTerm ? searchTerm.trim().toLowerCase() : "";

  // Sort nodes by priority descending
  const sorted = [...nodes].sort((a, b) => {
    const getPrio = (n) => {
      if (n.id === selectedNodeId) return 1000;
      if (term && n.label && n.label.toLowerCase().includes(term)) return 900;
      if (n.id === hoveredNodeId) return 800;
      if (activeFocusNeighbors && activeFocusNeighbors.has(n.id)) return 700;
      const deg = degrees[n.id] || 0;
      if (deg > 0) return 500 + deg;
      return 100;
    };
    return getPrio(b) - getPrio(a);
  });

  sorted.forEach((n) => {
    const pos = positions[n.id];
    if (!pos) return;

    const isHighPriority =
      n.id === selectedNodeId ||
      (term && n.label && n.label.toLowerCase().includes(term)) ||
      n.id === hoveredNodeId ||
      (activeFocusNeighbors && activeFocusNeighbors.has(n.id)) ||
      (degrees[n.id] || 0) > 0;

    const labelText = n.label || n.id;
    const w = Math.min(130, labelText.length * 6.8 + 12);
    const box = {
      left: pos.x - w / 2 - 3,
      right: pos.x + w / 2 + 3,
      top: pos.y + 14,
      bottom: pos.y + 32,
    };

    const collides = placedBoxes.some(
      (b) =>
        !(
          box.right < b.left ||
          box.left > b.right ||
          box.bottom < b.top ||
          box.top > b.bottom
        )
    );

    if (!collides || isHighPriority) {
      visibleLabels.add(n.id);
      placedBoxes.push(box);
    }
  });

  return visibleLabels;
}

export default function KnowledgeGraphView({ subjectId }) {
  const [graphData, setGraphData] = useState({ nodes: [], edges: [] });
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [hoveredNodeId, setHoveredNodeId] = useState(null);
  const [hoveredEdgeId, setHoveredEdgeId] = useState(null);

  // Zoom & Pan Navigation State
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });

  const svgRef = useRef(null);

  const fetchGraph = useCallback(async () => {
    if (!subjectId) return;
    try {
      setIsLoading(true);
      setError(null);
      const res = await apiClient.get(`/subjects/${subjectId}/graph`);
      if (res && Array.isArray(res.nodes) && Array.isArray(res.edges)) {
        setGraphData({ nodes: res.nodes, edges: res.edges });
      } else {
        setGraphData({ nodes: [], edges: [] });
      }
    } catch (err) {
      console.error("Failed to fetch subject knowledge graph:", err);
      setError(err?.message || "Failed to load knowledge graph");
    } finally {
      setIsLoading(false);
    }
  }, [subjectId]);

  useEffect(() => {
    fetchGraph();
  }, [fetchGraph]);

  // Compute 2D coordinates and metadata
  const { positions, nodeMeta, dimensions } = useMemo(() => {
    return computeGraphLayout(graphData.nodes, graphData.edges);
  }, [graphData.nodes, graphData.edges]);

  // Quick lookup of node label by id
  const nodeLabelMap = useMemo(() => {
    const map = {};
    (graphData.nodes || []).forEach((n) => {
      map[n.id] = n.label || n.id;
    });
    return map;
  }, [graphData.nodes]);

  // Active selected node metadata
  const selectedMeta = useMemo(() => {
    if (!selectedNodeId) return null;
    return nodeMeta[selectedNodeId] || null;
  }, [selectedNodeId, nodeMeta]);

  // Set of 1-hop neighbor IDs connected to active node (selected or hovered)
  const activeFocusNeighbors = useMemo(() => {
    const targetId = selectedNodeId || hoveredNodeId;
    if (!targetId || !nodeMeta[targetId]) return null;
    const neighbors = new Set();
    neighbors.add(targetId);
    nodeMeta[targetId].connections.forEach((c) => neighbors.add(c.peerId));
    return neighbors;
  }, [selectedNodeId, hoveredNodeId, nodeMeta]);

  // Node degrees dictionary for label prioritization
  const nodeDegrees = useMemo(() => {
    const degs = {};
    (graphData.nodes || []).forEach((n) => {
      degs[n.id] = nodeMeta[n.id]?.degree || 0;
    });
    return degs;
  }, [graphData.nodes, nodeMeta]);

  // Collision-free label visibility set
  const visibleLabelIds = useMemo(() => {
    return computeLabelVisibility(graphData.nodes, positions, nodeDegrees, {
      selectedNodeId,
      searchTerm,
      hoveredNodeId,
      activeFocusNeighbors,
      zoom,
    });
  }, [graphData.nodes, positions, nodeDegrees, selectedNodeId, searchTerm, hoveredNodeId, activeFocusNeighbors, zoom]);

  // Search match count
  const matchingNodeCount = useMemo(() => {
    if (!searchTerm.trim()) return 0;
    const term = searchTerm.toLowerCase().trim();
    return (graphData.nodes || []).filter(
      (n) => n.label && n.label.toLowerCase().includes(term)
    ).length;
  }, [graphData.nodes, searchTerm]);

  // Zoom controls
  const handleZoomIn = () => setZoom((z) => Math.min(2.5, +(z + 0.2).toFixed(2)));
  const handleZoomOut = () => setZoom((z) => Math.max(0.4, +(z - 0.2).toFixed(2)));
  const handleResetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setSelectedNodeId(null);
    setSearchTerm("");
  };

  const handleFitView = () => {
    const posList = Object.values(positions);
    if (posList.length === 0) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    posList.forEach((p) => {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    });
    const graphW = Math.max(300, maxX - minX + 160);
    const graphH = Math.max(300, maxY - minY + 160);
    const canvasW = dimensions.width;
    const canvasH = dimensions.height;
    const scale = Math.min(1.8, Math.max(0.5, Math.min(canvasW / graphW, canvasH / graphH)));
    const cX = (minX + maxX) / 2;
    const cY = (minY + maxY) / 2;
    setZoom(+scale.toFixed(2));
    setPan({
      x: Math.round(canvasW / 2 - cX * scale),
      y: Math.round(canvasH / 2 - cY * scale),
    });
  };

  // Pan interaction handlers
  const handleMouseDown = (e) => {
    if (e.target.closest("button") || e.target.closest(".detail-card") || e.target.closest(".node-group")) {
      return;
    }
    setIsDragging(true);
    setDragStart({ x: e.clientX - pan.x, y: e.clientY - pan.y });
  };

  const handleMouseMove = (e) => {
    if (!isDragging) return;
    setPan({
      x: e.clientX - dragStart.x,
      y: e.clientY - dragStart.y,
    });
  };

  const handleMouseUp = () => setIsDragging(false);

  // Wheel zoom handler: strictly guarded so scrolling over detail-card or controls never triggers graph zoom
  const handleWheel = (e) => {
    if (
      e.target.closest(".detail-card") ||
      e.target.closest(".graph-controls") ||
      e.target.closest("button") ||
      e.target.closest("input")
    ) {
      return; // Allow native scroll inside the detail drawer or form inputs
    }
    e.preventDefault();
    const zoomDelta = e.deltaY < 0 ? 0.1 : -0.1;
    setZoom((prev) => Math.min(2.5, Math.max(0.4, +(prev + zoomDelta).toFixed(2))));
  };

  // Keyboard navigation: ESC clears active selection
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === "Escape") {
        setSelectedNodeId(null);
        setHoveredNodeId(null);
        setHoveredEdgeId(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  if (isLoading) {
    return (
      <div
        className="card knowledge-graph-container"
        style={{
          padding: 40,
          textAlign: "center",
          color: "#64748b",
          marginTop: 20,
        }}
      >
        <Loader2 size={28} className="animate-spin" style={{ margin: "0 auto 12px" }} />
        <p style={{ margin: 0, fontSize: 14 }}>Loading Subject Knowledge Graph...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div
        className="card knowledge-graph-container"
        style={{
          padding: 30,
          textAlign: "center",
          color: "#ef4444",
          marginTop: 20,
        }}
      >
        <p style={{ margin: "0 0 12px", fontWeight: 600 }}>{error}</p>
        <button
          type="button"
          onClick={fetchGraph}
          style={{
            padding: "8px 16px",
            borderRadius: 8,
            border: "1px solid #ef4444",
            background: "transparent",
            color: "#ef4444",
            cursor: "pointer",
            fontWeight: 600,
          }}
        >
          Retry
        </button>
      </div>
    );
  }

  const nodesCount = graphData.nodes?.length || 0;
  const edgesCount = graphData.edges?.length || 0;

  return (
    <div className="card knowledge-graph-container" style={{ marginTop: 20, padding: 24 }}>
      {/* HEADER & CONTROLS */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 16,
          marginBottom: 18,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div className="upload-icon" style={{ flexShrink: 0 }}>
              <GitFork size={20} />
            </div>
            <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>
              Subject Knowledge Graph
            </h3>
          </div>
          <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
            Extracted concept terms & relationships ({nodesCount} concepts, {edgesCount} edges)
          </p>
        </div>

        {/* SEARCH & REFRESH */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
            <Search
              size={15}
              style={{
                position: "absolute",
                left: 10,
                color: "#64748b",
                pointerEvents: "none",
              }}
            />
            <input
              type="text"
              placeholder="Search concepts..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              style={{
                padding: "7px 30px 7px 32px",
                borderRadius: 8,
                border: "1px solid var(--border-color, #cbd5e1)",
                fontSize: 13,
                background: "var(--card-bg, #ffffff)",
                color: "inherit",
                width: 190,
              }}
            />
            {searchTerm && (
              <button
                type="button"
                onClick={() => setSearchTerm("")}
                title="Clear search"
                style={{
                  position: "absolute",
                  right: 8,
                  background: "transparent",
                  border: "none",
                  cursor: "pointer",
                  color: "#94a3b8",
                  padding: 2,
                  display: "flex",
                }}
              >
                <X size={14} />
              </button>
            )}
          </div>

          {searchTerm.trim() && (
            <span
              style={{
                fontSize: 12,
                color: matchingNodeCount > 0 ? "#2563eb" : "#ef4444",
                fontWeight: 600,
              }}
            >
              {matchingNodeCount} {matchingNodeCount === 1 ? "match" : "matches"}
            </span>
          )}

          <button
            type="button"
            onClick={fetchGraph}
            title="Refresh Knowledge Graph"
            style={{
              padding: 8,
              borderRadius: 8,
              border: "1px solid var(--border-color, #cbd5e1)",
              background: "var(--card-bg, #ffffff)",
              color: "#64748b",
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <RefreshCw size={16} />
          </button>
        </div>
      </div>

      {/* GRAPH CANVAS / SVG */}
      {nodesCount === 0 ? (
        <div
          style={{
            padding: 48,
            textAlign: "center",
            background: "#f8fafc",
            borderRadius: 12,
            border: "1px dashed #cbd5e1",
          }}
        >
          <GitFork size={38} style={{ color: "#94a3b8", margin: "0 auto 12px" }} />
          <h4 style={{ margin: "0 0 6px", color: "#334155", fontSize: 16 }}>No Concept Edges Extracted Yet</h4>
          <p className="muted" style={{ margin: 0, fontSize: 13 }}>
            Knowledge graph relationships will appear here automatically after lecture content generation.
          </p>
        </div>
      ) : (
        <div
          style={{
            position: "relative",
            width: "100%",
            height: 560,
            background: "var(--card-bg, #ffffff)",
            borderRadius: 12,
            border: "1px solid var(--border-color, #e2e8f0)",
            overflow: "hidden",
            cursor: isDragging ? "grabbing" : "grab",
          }}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseUp}
          onWheel={handleWheel}
        >
          {/* FLOATING ZOOM & VIEW CONTROLS */}
          <div
            className="graph-controls"
            style={{
              position: "absolute",
              top: 14,
              left: 14,
              zIndex: 10,
              display: "flex",
              alignItems: "center",
              gap: 4,
              padding: "4px 6px",
              background: "rgba(255, 255, 255, 0.94)",
              backdropFilter: "blur(6px)",
              borderRadius: 8,
              border: "1px solid #e2e8f0",
              boxShadow: "0 2px 8px rgba(0, 0, 0, 0.06)",
            }}
            onMouseDown={(e) => e.stopPropagation()}
            onWheel={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={handleZoomIn}
              title="Zoom In (+)"
              style={{
                background: "transparent",
                border: "none",
                cursor: "pointer",
                padding: "4px 6px",
                borderRadius: 4,
                color: "#334155",
                display: "flex",
                alignItems: "center",
              }}
            >
              <ZoomIn size={16} />
            </button>

            <span
              style={{
                fontSize: 11,
                fontWeight: 700,
                color: "#475569",
                minWidth: 38,
                textAlign: "center",
                userSelect: "none",
              }}
            >
              {Math.round(zoom * 100)}%
            </span>

            <button
              type="button"
              onClick={handleZoomOut}
              title="Zoom Out (-)"
              style={{
                background: "transparent",
                border: "none",
                cursor: "pointer",
                padding: "4px 6px",
                borderRadius: 4,
                color: "#334155",
                display: "flex",
                alignItems: "center",
              }}
            >
              <ZoomOut size={16} />
            </button>

            <div style={{ width: 1, height: 16, background: "#e2e8f0", margin: "0 2px" }} />

            <button
              type="button"
              onClick={handleFitView}
              title="Fit to View"
              style={{
                background: "transparent",
                border: "none",
                cursor: "pointer",
                padding: "4px 6px",
                borderRadius: 4,
                color: "#334155",
                display: "flex",
                alignItems: "center",
              }}
            >
              <Maximize2 size={15} />
            </button>

            <button
              type="button"
              onClick={handleResetView}
              title="Reset View"
              style={{
                background: "transparent",
                border: "none",
                cursor: "pointer",
                padding: "4px 6px",
                borderRadius: 4,
                color: "#334155",
                display: "flex",
                alignItems: "center",
              }}
            >
              <RotateCcw size={15} />
            </button>
          </div>

          {/* SVG GRAPH VIEWPORT */}
          <svg
            ref={svgRef}
            width="100%"
            height="100%"
            viewBox={`0 0 ${dimensions.width} ${dimensions.height}`}
            preserveAspectRatio="xMidYMid meet"
            style={{ width: "100%", height: "100%", display: "block" }}
          >
            <defs>
              <marker
                id="arrowhead-default"
                markerWidth="9"
                markerHeight="6"
                refX="8"
                refY="3"
                orient="auto"
              >
                <polygon points="0 0, 9 3, 0 6" fill="#94a3b8" />
              </marker>
              <marker
                id="arrowhead-highlight"
                markerWidth="10"
                markerHeight="7"
                refX="9"
                refY="3.5"
                orient="auto"
              >
                <polygon points="0 0, 10 3.5, 0 7" fill="#2563eb" />
              </marker>
            </defs>

            {/* TRANSFORMED GRAPH GROUP FOR PAN & ZOOM */}
            <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
              {/* EDGES LAYER */}
              {graphData.edges.map((edge) => {
                const srcPos = positions[edge.source];
                const tgtPos = positions[edge.target];
                if (!srcPos || !tgtPos) return null;

                const srcRadius = nodeMeta[edge.source]?.radius || 18;
                const tgtRadius = nodeMeta[edge.target]?.radius || 18;

                const isConnectedToSelected =
                  selectedNodeId &&
                  (edge.source === selectedNodeId || edge.target === selectedNodeId);

                const isConnectedToHovered =
                  hoveredNodeId &&
                  (edge.source === hoveredNodeId || edge.target === hoveredNodeId);

                const isHoveredEdge = hoveredEdgeId === edge.id;
                const isHighlighted = isConnectedToSelected || isConnectedToHovered || isHoveredEdge;

                // Dim edge if another node is selected/hovered and this edge is not incident to it
                const isDimmed = (selectedNodeId || hoveredNodeId) && !isHighlighted;

                const geom = calculateEdgeGeometry(srcPos, tgtPos, srcRadius, tgtRadius);

                // Show edge relationship badge when highlighted, hovered, or in small uncluttered graph
                const showEdgeLabel =
                  isHighlighted ||
                  isHoveredEdge ||
                  (graphData.edges.length <= 5 && !selectedNodeId && !hoveredNodeId);

                return (
                  <g
                    key={edge.id}
                    onMouseEnter={() => setHoveredEdgeId(edge.id)}
                    onMouseLeave={() => setHoveredEdgeId(null)}
                    style={{
                      cursor: "pointer",
                      opacity: isDimmed ? 0.22 : 1,
                      transition: "opacity 0.2s ease",
                    }}
                  >
                    {/* Transparent thick hit area line for easy hover */}
                    <line
                      x1={geom.startX}
                      y1={geom.startY}
                      x2={geom.endX}
                      y2={geom.endY}
                      stroke="transparent"
                      strokeWidth={18}
                    />

                    {/* Visible line */}
                    <line
                      x1={geom.startX}
                      y1={geom.startY}
                      x2={geom.endX}
                      y2={geom.endY}
                      stroke={isHighlighted ? "#2563eb" : "#cbd5e1"}
                      strokeWidth={isHighlighted ? 2.5 : 1.4}
                      markerEnd={isHighlighted ? "url(#arrowhead-highlight)" : "url(#arrowhead-default)"}
                      style={{ transition: "stroke 0.2s, stroke-width 0.2s" }}
                    />

                    {/* EDGE RELATIONSHIP BADGE */}
                    {showEdgeLabel && edge.label && (
                      <g transform={`translate(${geom.midX}, ${geom.midY})`}>
                        <rect
                          x={-(edge.label.length * 3.4 + 7)}
                          y={-9}
                          width={edge.label.length * 6.8 + 14}
                          height={18}
                          rx={5}
                          fill={isHighlighted ? "#dbeafe" : "#f8fafc"}
                          stroke={isHighlighted ? "#60a5fa" : "#e2e8f0"}
                          strokeWidth={1}
                          style={{ filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.06))" }}
                        />
                        <text
                          y={3.5}
                          textAnchor="middle"
                          fontSize={11}
                          fontWeight={600}
                          fill={isHighlighted ? "#1d4ed8" : "#475569"}
                          style={{ pointerEvents: "none", userSelect: "none" }}
                        >
                          {edge.label}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}

              {/* NODES LAYER */}
              {graphData.nodes.map((node) => {
                const pos = positions[node.id];
                const meta = nodeMeta[node.id];
                if (!pos || !meta) return null;

                const isSelected = selectedNodeId === node.id;
                const isHovered = hoveredNodeId === node.id;

                const isMatch =
                  searchTerm.trim() &&
                  node.label.toLowerCase().includes(searchTerm.toLowerCase().trim());

                // Focus logic: if a node is focused, dim nodes that aren't neighbors
                const isNeighbor = activeFocusNeighbors?.has(node.id);
                const isDimmed = (selectedNodeId || hoveredNodeId) && !isNeighbor;

                const radius = meta.radius + (isSelected ? 3.5 : isHovered ? 2 : 0);
                const isHub = meta.degree >= 3;

                // Color palette
                const nodeColor = isSelected
                  ? "#2563eb"
                  : isMatch
                  ? "#f59e0b"
                  : isHub
                  ? "#4f46e5"
                  : "#3b82f6";

                const showLabel =
                  isSelected ||
                  isHovered ||
                  isMatch ||
                  (activeFocusNeighbors && activeFocusNeighbors.has(node.id)) ||
                  visibleLabelIds.has(node.id);

                const displayLabel = isSelected || isHovered || isMatch
                  ? node.label
                  : truncateLabel(node.label, 16);

                return (
                  <g
                    key={node.id}
                    className="node-group"
                    transform={`translate(${pos.x}, ${pos.y})`}
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedNodeId(isSelected ? null : node.id);
                    }}
                    onMouseEnter={() => setHoveredNodeId(node.id)}
                    onMouseLeave={() => setHoveredNodeId(null)}
                    style={{
                      cursor: "pointer",
                      opacity: isDimmed ? 0.22 : 1,
                      transition: "opacity 0.2s ease",
                    }}
                    role="button"
                    tabIndex={0}
                    aria-label={`Concept: ${node.label} (${meta.degree} connections)`}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedNodeId(isSelected ? null : node.id);
                      }
                    }}
                  >
                    <title>
                      {`${node.label} (${meta.degree} ${meta.degree === 1 ? "connection" : "connections"})`}
                    </title>

                    {/* SELECTION HALO RING */}
                    {isSelected && (
                      <circle
                        r={radius + 6.5}
                        fill="none"
                        stroke="#93c5fd"
                        strokeWidth={3.5}
                        strokeDasharray="5 3"
                        style={{ pointerEvents: "none" }}
                      />
                    )}

                    {/* NODE BODY CIRCLE */}
                    <circle
                      r={radius}
                      fill={nodeColor}
                      stroke="#ffffff"
                      strokeWidth={isSelected ? 3.5 : 2.5}
                      style={{
                        transition: "r 0.2s cubic-bezier(0.34, 1.56, 0.64, 1), fill 0.2s ease",
                        filter: isSelected
                          ? "drop-shadow(0 4px 8px rgba(37, 99, 235, 0.35))"
                          : "drop-shadow(0 2px 4px rgba(0, 0, 0, 0.1))",
                      }}
                    />

                    {/* DEGREE BADGE IN CENTER IF HUB */}
                    {isHub && !isSelected && (
                      <text
                        y={4}
                        textAnchor="middle"
                        fontSize={10}
                        fontWeight={700}
                        fill="#ffffff"
                        style={{ pointerEvents: "none", userSelect: "none" }}
                      >
                        {meta.degree}
                      </text>
                    )}

                    {/* NODE CONCEPT LABEL */}
                    {showLabel && (
                      <g transform={`translate(0, ${radius + 15})`}>
                        {(isSelected || isMatch) && (
                          <rect
                            x={-(displayLabel.length * 3.6 + 8)}
                            y={-11}
                            width={displayLabel.length * 7.2 + 16}
                            height={18}
                            rx={5}
                            fill={isSelected ? "#2563eb" : "#fef3c7"}
                            stroke={isSelected ? "#1d4ed8" : "#f59e0b"}
                            strokeWidth={1}
                            style={{ filter: "drop-shadow(0 1px 3px rgba(0,0,0,0.1))" }}
                          />
                        )}
                        <text
                          y={2}
                          textAnchor="middle"
                          fontSize={isSelected ? 12.5 : isMatch ? 12 : 11}
                          fontWeight={isSelected ? 700 : isMatch || isHub ? 600 : 500}
                          fill={
                            isSelected
                              ? "#ffffff"
                              : isMatch
                              ? "#92400e"
                              : isHub
                              ? "#1e293b"
                              : "var(--text-main, #334155)"
                          }
                          style={{
                            paintOrder: isSelected || isMatch ? undefined : "stroke",
                            stroke: isSelected || isMatch ? undefined : "var(--card-bg, #ffffff)",
                            strokeWidth: isSelected || isMatch ? undefined : 3.5,
                            strokeLinejoin: "round",
                            userSelect: "none",
                            pointerEvents: "none",
                          }}
                        >
                          {displayLabel}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}
            </g>
          </svg>

          {/* FLOATING SELECTED CONCEPT DETAIL DRAWER */}
          {selectedMeta && (
            <div
              className="detail-card"
              style={{
                position: "absolute",
                bottom: 16,
                right: 16,
                maxWidth: 340,
                width: "calc(100% - 32px)",
                background: "rgba(255, 255, 255, 0.97)",
                backdropFilter: "blur(8px)",
                borderRadius: 12,
                border: "1px solid #cbd5e1",
                boxShadow: "0 10px 25px -5px rgba(0, 0, 0, 0.12), 0 8px 10px -6px rgba(0, 0, 0, 0.08)",
                padding: "16px 18px",
                zIndex: 20,
              }}
              onWheel={(e) => e.stopPropagation()}
              onMouseDown={(e) => e.stopPropagation()}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  gap: 12,
                  marginBottom: 10,
                }}
              >
                <div>
                  <span
                    style={{
                      display: "inline-block",
                      fontSize: 10.5,
                      fontWeight: 700,
                      textTransform: "uppercase",
                      letterSpacing: "0.05em",
                      color: "#2563eb",
                      marginBottom: 2,
                    }}
                  >
                    Concept Term
                  </span>
                  <h4 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "#0f172a" }}>
                    {selectedMeta.label}
                  </h4>
                </div>

                <button
                  type="button"
                  onClick={() => setSelectedNodeId(null)}
                  title="Close concept details"
                  style={{
                    background: "#f1f5f9",
                    border: "none",
                    borderRadius: 6,
                    padding: 4,
                    cursor: "pointer",
                    color: "#64748b",
                    display: "flex",
                  }}
                >
                  <X size={16} />
                </button>
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  marginBottom: 12,
                  fontSize: 12,
                  color: "#64748b",
                }}
              >
                <Layers size={14} style={{ color: "#2563eb" }} />
                <span>
                  <strong>{selectedMeta.degree}</strong> direct relationship{selectedMeta.degree === 1 ? "" : "s"}
                </span>
              </div>

              {/* CONNECTIONS LIST: Independently scrollable without triggering graph zoom */}
              {selectedMeta.connections.length > 0 ? (
                <div
                  className="detail-connections-scroll"
                  style={{ maxHeight: 180, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}
                  onWheel={(e) => e.stopPropagation()}
                >
                  {selectedMeta.connections.map((c, i) => {
                    const peerName = nodeLabelMap[c.peerId] || c.peerId;
                    return (
                      <button
                        key={`${c.edgeId}-${i}`}
                        type="button"
                        onClick={() => setSelectedNodeId(c.peerId)}
                        title={`Select ${peerName}`}
                        style={{
                          textAlign: "left",
                          padding: "6px 10px",
                          borderRadius: 6,
                          border: "1px solid #e2e8f0",
                          background: "#f8fafc",
                          cursor: "pointer",
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 8,
                          fontSize: 12,
                          transition: "background 0.15s, border-color 0.15s",
                        }}
                        onMouseEnter={(e) => {
                          e.currentTarget.style.background = "#eff6ff";
                          e.currentTarget.style.borderColor = "#93c5fd";
                        }}
                        onMouseLeave={(e) => {
                          e.currentTarget.style.background = "#f8fafc";
                          e.currentTarget.style.borderColor = "#e2e8f0";
                        }}
                      >
                        <span style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                          {c.type === "out" ? (
                            <ArrowRight size={13} style={{ color: "#2563eb", flexShrink: 0 }} />
                          ) : (
                            <ArrowLeft size={13} style={{ color: "#059669", flexShrink: 0 }} />
                          )}
                          <span style={{ color: "#64748b", fontSize: 11, fontStyle: "italic", flexShrink: 0 }}>
                            [{c.label}]
                          </span>
                          <strong style={{ color: "#1e293b", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {peerName}
                          </strong>
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="muted" style={{ margin: 0, fontSize: 12 }}>
                  No connected edges for this concept.
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
