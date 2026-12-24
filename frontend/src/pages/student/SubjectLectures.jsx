import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Clock,
  Layers,
  Network,
  PlayCircle,
  RefreshCw,
} from "lucide-react";
import { useEffect, useState, useRef } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { apiClient } from "../../api/client";
import KnowledgeGraphView from "../../components/knowledge_graph/KnowledgeGraphView";

export default function SubjectLectures() {
  const { subjectId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const requestedTab = searchParams.get("tab");
  const [activeTab, setActiveTab] = useState(
    requestedTab === "graph" || requestedTab === "all" ? requestedTab : "lectures",
  );

  const [subject, setSubject] = useState(null);
  const [batches, setBatches] = useState([]);
  const [lectures, setLectures] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const handleTabChange = (tab) => {
    setActiveTab(tab);
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (tab === "lectures") {
        next.delete("tab");
      } else {
        next.set("tab", tab);
      }
      return next;
    });
  };

  const fetchData = async () => {
    try {
      setLoading(true);
      setError(null);

      // 1. Fetch subjects list and enrolled batches concurrently
      const [subjectsRes, batchesRes] = await Promise.allSettled([
        apiClient.get("/subjects"),
        apiClient.get(`/subjects/${subjectId}/batches`),
      ]);

      if (!isMountedRef.current) return;

      let currentSubject = null;
      if (subjectsRes.status === "fulfilled") {
        const subjectsList = Array.isArray(subjectsRes.value)
          ? subjectsRes.value
          : subjectsRes.value?.data || [];
        currentSubject = subjectsList.find(
          (s) => String(s.id) === String(subjectId),
        );
        setSubject(currentSubject || null);
      } else {
        setSubject(null);
      }

      let enrolledBatches = [];
      if (batchesRes.status === "fulfilled") {
        enrolledBatches = Array.isArray(batchesRes.value)
          ? batchesRes.value
          : batchesRes.value?.data || [];
        setBatches(enrolledBatches);
      } else {
        setBatches([]);
      }

      // If both initial requests failed
      if (subjectsRes.status === "rejected" && batchesRes.status === "rejected") {
        setError(
          batchesRes.reason?.message ||
            subjectsRes.reason?.message ||
            "Failed to load subject details. Please try again.",
        );
        setLoading(false);
        return;
      }

      // If subject metadata fetched but not found in student's enrolled subjects
      if (subjectsRes.status === "fulfilled" && !currentSubject) {
        setLectures([]);
        setLoading(false);
        return;
      }

      // If no enrolled batches exist for this subject
      if (enrolledBatches.length === 0) {
        setLectures([]);
        setLoading(false);
        return;
      }

      // 2. Fetch lectures for each enrolled batch concurrently
      const lectureResults = await Promise.allSettled(
        enrolledBatches.map((b) => apiClient.get(`/lectures?batch_id=${b.id}`)),
      );

      if (!isMountedRef.current) return;

      // Combine broadcast lectures from all enrolled batches
      const allLectures = [];
      const seenIds = new Set();
      let hasAnySuccess = false;

      for (const res of lectureResults) {
        if (res.status === "fulfilled") {
          hasAnySuccess = true;
          const batchLectures = Array.isArray(res.value)
            ? res.value
            : res.value?.data || [];
          for (const lecture of batchLectures) {
            if (
              (lecture.status || "").toLowerCase() === "broadcast" &&
              !seenIds.has(lecture.id)
            ) {
              seenIds.add(lecture.id);
              allLectures.push(lecture);
            }
          }
        }
      }

      if (!hasAnySuccess && lectureResults.length > 0) {
        const firstError = lectureResults.find((r) => r.status === "rejected")?.reason;
        setError(firstError?.message || "Failed to load lectures. Please try again.");
      }

      setLectures(allLectures);
    } catch (err) {
      if (isMountedRef.current) {
        console.error("Failed to load subject lectures:", err);
        setError(
          err.message || "Failed to load lectures. Please try again.",
        );
      }
    } finally {
      if (isMountedRef.current) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    if (subjectId) {
      fetchData();
    }
  }, [subjectId]);

  const formatDate = (isoString) => {
    if (!isoString) return "";
    try {
      return new Date(isoString).toLocaleDateString("en-US", {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
    } catch {
      return isoString;
    }
  };

  const formatFileSize = (bytes) => {
    if (!bytes || isNaN(bytes)) return null;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  if (loading) {
    return (
      <div className="page">
        <section className="details-page-header">
          <div>
            <p className="eyebrow">SUBJECT</p>
            <h1>Loading Subject...</h1>
          </div>
          <button
            className="secondary-button"
            onClick={() => navigate("/student/subjects")}
          >
            <ArrowLeft size={17} /> Back
          </button>
        </section>
        <div className="details-empty-state">
          <RefreshCw size={32} className="animate-spin" />
          <p>Loading lectures...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <section className="details-page-header">
          <div>
            <p className="eyebrow">SUBJECT</p>
            <h1>Error Loading Subject</h1>
            <p className="muted">{error}</p>
          </div>
          <button
            className="secondary-button"
            onClick={() => navigate("/student/subjects")}
          >
            <ArrowLeft size={17} /> Back
          </button>
        </section>
        <div className="details-empty-state">
          <AlertCircle size={38} />
          <h3>Failed to load lectures</h3>
          <p>{error}</p>
          <button
            type="button"
            className="secondary-action-button"
            onClick={fetchData}
          >
            <RefreshCw size={15} /> Retry
          </button>
        </div>
      </div>
    );
  }

  if (!subject) {
    return (
      <div className="page">
        <div className="page-header">
          <div>
            <p className="eyebrow">SUBJECT</p>
            <h1>Subject Not Found</h1>
            <p className="muted">The requested subject could not be found or you are not enrolled.</p>
          </div>

          <button
            className="secondary-button"
            onClick={() => navigate("/student/subjects")}
          >
            <ArrowLeft size={17} /> Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      <section className="details-page-header">
        <div>
          <p className="eyebrow">SUBJECT</p>
          <h1>{subject.name}</h1>
          <p className="muted">
            {subject.code ? `${subject.code} • ` : ""}View lectures and explore
            the interactive knowledge graph.
          </p>
        </div>

        <button
          className="secondary-button"
          onClick={() => navigate("/student/subjects")}
        >
          <ArrowLeft size={17} />
          Back
        </button>
      </section>

      {/* =================================================
          TAB NAVIGATION (Lectures / Knowledge Graph / Both)
      ================================================= */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          marginTop: 20,
          marginBottom: 24,
          borderBottom: "1px solid #e2e8f0",
          paddingBottom: 12,
        }}
      >
        <button
          type="button"
          onClick={() => handleTabChange("lectures")}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            padding: "8px 16px",
            borderRadius: 8,
            border: activeTab === "lectures" ? "1px solid #0f274f" : "1px solid #e2e8f0",
            background: activeTab === "lectures" ? "#0f274f" : "#ffffff",
            color: activeTab === "lectures" ? "#ffffff" : "#475569",
            fontWeight: 600,
            fontSize: 14,
            cursor: "pointer",
            transition: "all 0.15s ease",
          }}
        >
          <BookOpen size={16} />
          <span>Posted Lectures</span>
          <span
            style={{
              padding: "2px 7px",
              borderRadius: 9999,
              fontSize: 11,
              fontWeight: 700,
              background: activeTab === "lectures" ? "rgba(255, 255, 255, 0.2)" : "#e2e8f0",
              color: activeTab === "lectures" ? "#ffffff" : "#1e293b",
            }}
          >
            {lectures.length}
          </span>
        </button>

        <button
          type="button"
          onClick={() => handleTabChange("graph")}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            padding: "8px 16px",
            borderRadius: 8,
            border: activeTab === "graph" ? "1px solid #0f274f" : "1px solid #e2e8f0",
            background: activeTab === "graph" ? "#0f274f" : "#ffffff",
            color: activeTab === "graph" ? "#ffffff" : "#475569",
            fontWeight: 600,
            fontSize: 14,
            cursor: "pointer",
            transition: "all 0.15s ease",
          }}
        >
          <Network size={16} />
          <span>Subject Knowledge Graph</span>
        </button>

        <button
          type="button"
          onClick={() => handleTabChange("all")}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "8px 14px",
            borderRadius: 8,
            border: activeTab === "all" ? "1px solid #0f274f" : "1px solid #e2e8f0",
            background: activeTab === "all" ? "#0f274f" : "#ffffff",
            color: activeTab === "all" ? "#ffffff" : "#64748b",
            fontWeight: 600,
            fontSize: 13,
            cursor: "pointer",
            transition: "all 0.15s ease",
          }}
        >
          <Layers size={15} />
          <span>View Both</span>
        </button>
      </div>

      {batches.length === 0 ? (
        <div className="details-empty-state">
          <BookOpen size={38} />
          <h3>No enrolled batches</h3>
          <p>You are not currently enrolled in any active batch for this subject.</p>
        </div>
      ) : (
        <>
          {(activeTab === "lectures" || activeTab === "all") && (
            <section className="details-lectures-section">
              <div className="details-section-header">
                <div>
                  <p className="eyebrow">LECTURES</p>
                  <h2>Available Lectures</h2>
                  <p className="muted">
                    Select a lecture to view its learning materials.
                  </p>
                </div>
              </div>

              {lectures.length === 0 ? (
                <div className="details-empty-state">
                  <BookOpen size={38} />
                  <h3>No lectures available</h3>
                  <p>
                    Broadcast lectures for this subject will appear here when they are
                    available.
                  </p>
                  <button
                    type="button"
                    className="secondary-action-button"
                    onClick={() => handleTabChange("graph")}
                    style={{ marginTop: 12, display: "inline-flex", alignItems: "center", gap: 6 }}
                  >
                    <Network size={16} />
                    View Subject Knowledge Graph
                  </button>
                </div>
              ) : (
                <div className="details-lecture-list">
                  {lectures.map((lecture) => (
                    <button
                      type="button"
                      className="details-lecture-card"
                      key={lecture.id}
                      onClick={() => navigate(`/student/lectures/${lecture.id}`)}
                    >
                      <div className="details-lecture-main">
                        <div className="details-lecture-icon">
                          <PlayCircle size={20} />
                        </div>

                        <div className="details-lecture-content">
                          <div className="details-lecture-top">
                            <span className="details-lecture-label">Lecture</span>

                            {lecture.status && (
                              <span className="details-status processed">
                                {lecture.status}
                              </span>
                            )}
                          </div>

                          <h3>{lecture.title}</h3>

                          <div className="details-lecture-meta">
                            {lecture.created_at && (
                              <span>{formatDate(lecture.created_at)}</span>
                            )}
                            {lecture.file_size && (
                              <>
                                <span className="meta-separator">•</span>
                                <span className="meta-with-icon">
                                  <Clock size={14} />
                                  {formatFileSize(lecture.file_size)}
                                </span>
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="details-lecture-arrow">
                        <ArrowRight size={18} />
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* =================================================
              STUDENT KNOWLEDGE GRAPH SECTION
          ================================================= */}
          {(activeTab === "graph" || activeTab === "all") && (
            <div style={{ marginTop: activeTab === "all" ? 32 : 0 }}>
              <KnowledgeGraphView subjectId={subjectId} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
