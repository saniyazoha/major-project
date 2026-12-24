import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  Bell,
  Bot,
  CheckCircle2,
  Clock,
  GraduationCap,
  HelpCircle,
  Info,
  RefreshCw,
  Send,
  Sparkles,
  User,
} from "lucide-react";

import { apiClient } from "../../api/client";
import { useAuthContext } from "../../context/AuthContext";
import {
  getSeenDoubtIds,
  markDoubtAsSeen,
  markDoubtsAsSeen,
  isDoubtUnread,
} from "../../utils/doubtNotifications";

export default function StudentQA() {
  const { lectureId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { user } = useAuthContext();
  const studentId = user?.id || user?.username || "default";

  // Mode: "ai" | "lecture" (default to "ai")
  const requestedMode = searchParams.get("mode");
  const initialMode =
    requestedMode === "lecture" || requestedMode === "lecturer"
      ? "lecture"
      : "ai";
  const [mode, setMode] = useState(initialMode);

  const [lecture, setLecture] = useState(null);
  const [doubts, setDoubts] = useState([]);
  const [seenDoubtIds, setSeenDoubtIds] = useState(() =>
    getSeenDoubtIds(studentId),
  );

  const [aiMessages, setAiMessages] = useState([]);
  const [aiQuestion, setAiQuestion] = useState("");
  const [aiQuota, setAiQuota] = useState({
    remaining: null,
    limit: null,
    usedToday: null,
    resetsAt: "00:00 UTC",
  });
  const [doubtQuestion, setDoubtQuestion] = useState("");

  const [loading, setLoading] = useState(true);
  const [isAiLoading, setIsAiLoading] = useState(false);
  const [isDoubtSubmitting, setIsDoubtSubmitting] = useState(false);
  const [doubtError, setDoubtError] = useState(null);
  const [doubtSuccess, setDoubtSuccess] = useState(null);

  const [error, setError] = useState(null);
  const [errorStatus, setErrorStatus] = useState(null);

  const activeLectureIdRef = useRef(lectureId);
  const activeAiRequestRef = useRef(0);

  // Synchronize lecture tracking and invalidate in-flight AI requests on lecture change
  useEffect(() => {
    activeLectureIdRef.current = lectureId;
    activeAiRequestRef.current += 1;
    setIsAiLoading(false);
    setAiQuestion("");
  }, [lectureId]);

  // Synchronize seen set when student user identity changes
  useEffect(() => {
    setSeenDoubtIds(getSeenDoubtIds(studentId));
  }, [studentId]);

  const handleModeChange = (newMode) => {
    setMode(newMode);
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (newMode === "ai") {
        next.delete("mode");
      } else {
        next.set("mode", "lecture");
      }
      return next;
    });
  };

  /* =========================================================
     FETCH LECTURE & DOUBTS FROM BACKEND
  ========================================================= */

  const fetchData = async () => {
    try {
      setLoading(true);
      setError(null);
      setErrorStatus(null);

      const [lecData, doubtsDataRes, quotaRes] = await Promise.all([
        apiClient.get(`/lectures/${lectureId}`),
        apiClient.get(`/lectures/${lectureId}/doubts`),
        apiClient.get(`/lectures/${lectureId}/ask-ai/quota`).catch(() => null),
      ]);

      setLecture(lecData);
      setDoubts(Array.isArray(doubtsDataRes) ? doubtsDataRes : []);
      if (quotaRes) {
        setAiQuota({
          remaining: quotaRes.remaining_questions,
          limit: quotaRes.daily_limit,
          usedToday: quotaRes.used_today,
          resetsAt: quotaRes.resets_at || "00:00 UTC",
        });
      }
    } catch (err) {
      console.error("Failed to load lecture or doubts for QA:", err);
      setErrorStatus(err?.status || 500);
      setError(err?.message || "Failed to load lecture Q&A.");
      setLecture(null);
      setDoubts([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (lectureId) {
      fetchData();
    }
  }, [lectureId]);

  /* =========================================================
     AUTOMATIC UPDATES: PERIODIC POLLING FOR FACULTY ANSWERS
  ========================================================= */

  useEffect(() => {
    if (!lectureId) return;

    // Poll every 15 seconds while student interface is active
    const pollTimer = setInterval(async () => {
      // Do not poll if the browser tab/document is hidden
      if (typeof document !== "undefined" && document.hidden) return;

      try {
        const freshDoubts = await apiClient.get(`/lectures/${lectureId}/doubts`);
        if (Array.isArray(freshDoubts)) {
          setDoubts(freshDoubts);
        }
      } catch (err) {
        // Silent failure for periodic background poll
        console.debug("Silent doubt poll notice:", err?.message);
      }
    }, 15000);

    return () => clearInterval(pollTimer);
  }, [lectureId]);

  /* =========================================================
     ASK AI MESSAGES INITIALIZATION & RESET PER LECTURE
  ========================================================= */

  useEffect(() => {
    if (lecture?.title) {
      setAiMessages([
        {
          id: `welcome-ai-${lecture.id}`,
          type: "ai",
          text: `Hello! I'm LectaAI, your lecture assistant. I have reviewed the transcript for "${lecture.title}". What would you like to ask or clarify about this lecture's concepts?`,
          referenced: false,
        },
      ]);
    } else {
      setAiMessages([]);
    }
  }, [lecture?.id, lecture?.title]);

  /* =========================================================
     UNREAD NOTIFICATION CALCULATIONS & ACTIONS
  ========================================================= */

  const unreadDoubts = useMemo(() => {
    return doubts.filter((d) => isDoubtUnread(d, studentId, seenDoubtIds));
  }, [doubts, studentId, seenDoubtIds]);

  const unreadCount = unreadDoubts.length;

  const handleMarkDoubtSeen = (doubtId) => {
    markDoubtAsSeen(doubtId, studentId);
    setSeenDoubtIds((prev) => new Set([...prev, Number(doubtId)]));
  };

  const handleMarkAllSeen = () => {
    const ids = unreadDoubts.map((d) => d.id);
    markDoubtsAsSeen(ids, studentId);
    setSeenDoubtIds((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(Number(id)));
      return next;
    });
  };

  const handleViewAnswer = (doubt) => {
    handleModeChange("lecture");
    if (doubt?.id) {
      handleMarkDoubtSeen(doubt.id);
      setTimeout(() => {
        const el = document.getElementById(`doubt-${doubt.id}`);
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }, 100);
    }
  };

  /* =========================================================
     SUBMIT QUESTION TO AI ASSISTANT
  ========================================================= */

  const askAI = async (e) => {
    if (e) e.preventDefault();
    const cleaned = aiQuestion.trim();
    if (!cleaned || isAiLoading) return;

    const currentLectureId = lectureId;
    const currentRequestId = ++activeAiRequestRef.current;

    const userMessage = {
      id: `user-${Date.now()}`,
      type: "user",
      text: cleaned,
      timestamp: new Date().toISOString(),
    };

    setAiMessages((prev) => [...prev, userMessage]);
    setAiQuestion("");
    setIsAiLoading(true);

    try {
      const response = await apiClient.post(`/lectures/${lectureId}/ask-ai`, {
        question: cleaned,
      });

      // Discard response if lecture switched or newer request was made
      if (
        activeLectureIdRef.current !== currentLectureId ||
        activeAiRequestRef.current !== currentRequestId
      ) {
        return;
      }

      if (typeof response.remaining_questions === "number") {
        setAiQuota((prev) => ({
          ...prev,
          remaining: response.remaining_questions,
          limit: response.daily_limit ?? prev.limit,
        }));
      }

      const isNoContext =
        typeof response.answer === "string" &&
        response.answer.includes("does not contain enough relevant information");

      const aiAnswerMessage = {
        id: `ai-${Date.now()}`,
        type: "ai",
        text: response.answer,
        referenced: !isNoContext,
        isNoContext: isNoContext,
        timestamp: new Date().toISOString(),
      };

      setAiMessages((prev) => [...prev, aiAnswerMessage]);
    } catch (err) {
      // Discard error if lecture switched or newer request was made
      if (
        activeLectureIdRef.current !== currentLectureId ||
        activeAiRequestRef.current !== currentRequestId
      ) {
        return;
      }

      console.error("Ask AI failed:", err);
      let errorText = "Failed to get AI answer. Please try again.";

      if (err?.status === 429) {
        setAiQuota((prev) => ({
          ...prev,
          remaining: 0,
        }));
        errorText =
          err?.message ||
          "You have reached your daily limit of questions for today. Your question quota will reset at 00:00 UTC.";
      } else if (err?.status === 409) {
        const msg = (err?.message || "").toLowerCase();
        if (msg.includes("empty") || msg.includes("unavailable")) {
          errorText =
            "AI answers are not available because the transcript for this lecture is empty or unavailable.";
        } else {
          errorText =
            "AI answers are not available yet because this lecture transcript is still being processed or is not ready.";
        }
      } else if (err?.status === 403) {
        errorText = "You do not have permission to ask questions about this lecture.";
      } else if (err?.status === 404) {
        errorText = "Lecture not found.";
      } else if (err?.status === 500) {
        errorText =
          "The AI service encountered an issue generating a response. Please try again in a moment.";
      } else if (err?.status === 0) {
        errorText =
          "Network error: unable to connect to the server. Please check your connection and try again.";
      } else if (err?.message) {
        errorText = err.message;
      }

      const errorMessage = {
        id: `ai-err-${Date.now()}`,
        type: "ai",
        text: errorText,
        referenced: false,
        isError: true,
        timestamp: new Date().toISOString(),
      };

      setAiMessages((prev) => [...prev, errorMessage]);
    } finally {
      if (
        activeLectureIdRef.current === currentLectureId &&
        activeAiRequestRef.current === currentRequestId
      ) {
        setIsAiLoading(false);
      }
    }
  };

  /* =========================================================
     SUBMIT DOUBT TO HUMAN LECTURER
  ========================================================= */

  const submitDoubt = async (e) => {
    if (e) e.preventDefault();
    const cleaned = doubtQuestion.trim();
    if (!cleaned || isDoubtSubmitting) return;

    setIsDoubtSubmitting(true);
    setDoubtError(null);
    setDoubtSuccess(null);

    try {
      const createdDoubt = await apiClient.post(`/lectures/${lectureId}/doubts`, {
        question: cleaned,
      });
      setDoubts((prev) => [createdDoubt, ...prev]);
      setDoubtQuestion("");
      setDoubtSuccess(
        "Your doubt has been submitted to your course lecturer. You will see their answer here once reviewed.",
      );
    } catch (err) {
      console.error("Failed to submit doubt:", err);
      setDoubtError(
        err?.message || "Failed to submit doubt to faculty. Please try again.",
      );
    } finally {
      setIsDoubtSubmitting(false);
    }
  };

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

  const pendingCount = useMemo(() => {
    return doubts.filter((d) => (d.status || "").toLowerCase() !== "answered")
      .length;
  }, [doubts]);

  const answeredCount = useMemo(() => {
    return doubts.filter((d) => (d.status || "").toLowerCase() === "answered")
      .length;
  }, [doubts]);

  /* =========================================================
     VALIDATION & LOADING STATES
  ========================================================= */

  if (loading) {
    return (
      <div className="page student-page">
        <div className="card student-resource-empty" style={{ marginTop: 20 }}>
          <RefreshCw size={32} className="animate-spin" />
          <p style={{ marginTop: 12 }}>Loading Q&A...</p>
        </div>
      </div>
    );
  }

  if (errorStatus === 403 || errorStatus === 404 || !lecture) {
    return (
      <div className="page student-page">
        <div className="card student-resource-empty" style={{ marginTop: 20 }}>
          <h3>
            {errorStatus === 403
              ? "Lecture Access Restricted"
              : "Lecture Not Found"}
          </h3>
          <p>{error || "The requested lecture Q&A is not accessible."}</p>
        </div>
      </div>
    );
  }

  return (
    <div
      className="page student-page"
      style={{
        maxWidth: "1200px",
        margin: "0 auto",
      }}
    >
      {/* =====================================================
          RESOURCE TABS
      ===================================================== */}

      <section>
        <div style={tabContainerStyle}>
          <button
            type="button"
            style={tabStyle}
            onClick={() => navigate(`/student/lectures/${lecture.id}/notes`)}
          >
            Notes
          </button>

          <button
            type="button"
            style={tabStyle}
            onClick={() =>
              navigate(`/student/lectures/${lecture.id}/flashcards`)
            }
          >
            Flashcards
          </button>

          <button
            type="button"
            style={tabStyle}
            onClick={() => navigate(`/student/lectures/${lecture.id}/quiz`)}
          >
            Quiz
          </button>

          <button
            type="button"
            style={tabStyle}
            onClick={() =>
              navigate(`/student/lectures/${lecture.id}/transcript`)
            }
          >
            Transcript
          </button>

          <button
            type="button"
            style={{
              ...activeTabStyle,
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <span>Ask</span>
            {unreadCount > 0 && (
              <span
                style={{
                  padding: "1px 6px",
                  borderRadius: 9999,
                  background: "#10b981",
                  color: "#ffffff",
                  fontSize: 10,
                  fontWeight: 700,
                  lineHeight: 1.2,
                }}
              >
                {unreadCount}
              </span>
            )}
          </button>
        </div>
      </section>

      {/* =====================================================
          IN-APP VISIBLE NOTIFICATION BANNER (When Answers Awaiting)
      ===================================================== */}
      {unreadCount > 0 && (
        <section
          style={{
            marginTop: 18,
            marginBottom: -6,
          }}
        >
          <div
            className="card"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 14,
              padding: "14px 20px",
              borderRadius: 14,
              background: "linear-gradient(90deg, #ecfdf5 0%, #f0fdf4 100%)",
              border: "1px solid #6ee7b7",
              boxShadow: "0 4px 14px rgba(16, 185, 129, 0.12)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <div
                style={{
                  width: 36,
                  height: 36,
                  borderRadius: "50%",
                  background: "#10b981",
                  color: "#ffffff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                <Bell size={18} />
              </div>
              <div>
                <strong style={{ color: "#065f46", fontSize: 15 }}>
                  Your lecturer answered your doubt{unreadCount > 1 ? "s" : ""}!
                </strong>
                <p
                  style={{
                    margin: "2px 0 0",
                    color: "#047857",
                    fontSize: 13,
                    lineHeight: 1.4,
                  }}
                >
                  {unreadCount === 1
                    ? `Your question "${unreadDoubts[0].question.slice(0, 75)}${
                        unreadDoubts[0].question.length > 75 ? "..." : ""
                      }" has received a faculty response.`
                    : `${unreadCount} of your submitted doubts have received new faculty answers.`}
                </p>
              </div>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <button
                type="button"
                onClick={() => handleViewAnswer(unreadDoubts[0])}
                style={{
                  padding: "7px 16px",
                  borderRadius: 8,
                  background: "#059669",
                  color: "#ffffff",
                  fontSize: 13,
                  fontWeight: 600,
                  border: "none",
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  boxShadow: "0 2px 5px rgba(5, 150, 105, 0.2)",
                }}
              >
                <GraduationCap size={15} />
                <span>View Answer{unreadCount > 1 ? "s" : ""}</span>
              </button>

              <button
                type="button"
                onClick={handleMarkAllSeen}
                style={{
                  padding: "7px 13px",
                  borderRadius: 8,
                  background: "#ffffff",
                  color: "#065f46",
                  border: "1px solid #a7f3d0",
                  fontSize: 12,
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Mark as seen
              </button>
            </div>
          </div>
        </section>
      )}

      {/* =====================================================
          ASK HEADER
      ===================================================== */}

      <section
        style={{
          marginTop: 24,
        }}
      >
        <p
          style={{
            margin: 0,
            color: "#627188",
            fontSize: 11,
            fontWeight: 700,
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          {lecture.subject_id ? `Subject #${lecture.subject_id}` : "LECTURE Q&A"}
        </p>

        <h1
          style={{
            margin: "7px 0 0",
            color: "#0f274f",
            fontSize: 28,
            lineHeight: 1.3,
          }}
        >
          Q&amp;A: {lecture.title}
        </h1>

        <p
          style={{
            margin: "7px 0 0",
            color: "#627188",
            fontSize: 13,
            lineHeight: 1.6,
          }}
        >
          Interact with the AI assistant for instant transcript-grounded answers, or submit direct doubts to your course lecturer.
        </p>
      </section>

      {/* =====================================================
          MODE SELECTOR: ASK AI vs ASK LECTURER
      ===================================================== */}

      <section
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
          gap: 14,
          marginTop: 20,
          marginBottom: 20,
        }}
      >
        {/* Tab 1: Ask AI */}
        <button
          type="button"
          onClick={() => handleModeChange("ai")}
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 14,
            padding: "16px 18px",
            borderRadius: 14,
            border: mode === "ai" ? "2px solid #4f46e5" : "1px solid #e2e8f0",
            background: mode === "ai" ? "#faf5ff" : "#ffffff",
            cursor: "pointer",
            textAlign: "left",
            boxShadow:
              mode === "ai"
                ? "0 4px 14px rgba(79, 70, 229, 0.12)"
                : "0 1px 3px rgba(0,0,0,0.04)",
            transition: "all 0.15s ease",
          }}
        >
          <div
            style={{
              width: 40,
              height: 40,
              borderRadius: 10,
              background: mode === "ai" ? "#4f46e5" : "#eef2f7",
              color: mode === "ai" ? "#ffffff" : "#4f46e5",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              flexShrink: 0,
            }}
          >
            <Bot size={22} />
          </div>
          <div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 7,
              }}
            >
              <span
                style={{
                  fontSize: 15,
                  fontWeight: 700,
                  color: mode === "ai" ? "#312e81" : "#0f274f",
                }}
              >
                Ask AI Assistant
              </span>
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 700,
                  padding: "1px 6px",
                  borderRadius: 4,
                  background: mode === "ai" ? "#e0e7ff" : "#f1f5f9",
                  color: mode === "ai" ? "#4338ca" : "#64748b",
                }}
              >
                Instant
              </span>
            </div>
            <p
              style={{
                margin: "4px 0 0",
                fontSize: 12,
                color: "#64748b",
                lineHeight: 1.4,
              }}
            >
              Instant concept answers grounded directly in the lecture transcript.
            </p>
          </div>
        </button>

        {/* Tab 2: Ask Lecturer */}
        <button
          type="button"
          onClick={() => handleModeChange("lecture")}
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 14,
            padding: "16px 18px",
            borderRadius: 14,
            border:
              mode === "lecture" ? "2px solid #0f274f" : "1px solid #e2e8f0",
            background: mode === "lecture" ? "#f0f4f9" : "#ffffff",
            cursor: "pointer",
            textAlign: "left",
            boxShadow:
              mode === "lecture"
                ? "0 4px 14px rgba(15, 39, 79, 0.12)"
                : "0 1px 3px rgba(0,0,0,0.04)",
            transition: "all 0.15s ease",
          }}
        >
          <div
            style={{
              width: 40,
              height: 40,
              borderRadius: 10,
              background: mode === "lecture" ? "#0f274f" : "#eef2f7",
              color: mode === "lecture" ? "#ffffff" : "#0f274f",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              flexShrink: 0,
            }}
          >
            <GraduationCap size={22} />
          </div>
          <div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 7,
              }}
            >
              <span
                style={{
                  fontSize: 15,
                  fontWeight: 700,
                  color: mode === "lecture" ? "#0f274f" : "#0f274f",
                }}
              >
                Ask Course Lecturer
              </span>
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 700,
                  padding: "1px 6px",
                  borderRadius: 4,
                  background:
                    unreadCount > 0
                      ? "#ecfdf5"
                      : mode === "lecture"
                      ? "#dbeafe"
                      : "#f1f5f9",
                  color:
                    unreadCount > 0
                      ? "#047857"
                      : mode === "lecture"
                      ? "#1e40af"
                      : "#64748b",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                {unreadCount > 0 && (
                  <span
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: "50%",
                      background: "#10b981",
                      display: "inline-block",
                    }}
                  />
                )}
                {unreadCount > 0
                  ? `${unreadCount} New Answer${unreadCount > 1 ? "s" : ""}`
                  : `${doubts.length} ${doubts.length === 1 ? "Doubt" : "Doubts"}`}
              </span>
            </div>
            <p
              style={{
                margin: "4px 0 0",
                fontSize: 12,
                color: "#64748b",
                lineHeight: 1.4,
              }}
            >
              Submit questions to your professor. Personal replies appear below once answered.
            </p>
          </div>
        </button>
      </section>

      {/* =====================================================
          MODE CONTENT
      ===================================================== */}

      {mode === "ai" ? (
        /* ===================================================
           ASK AI INTERFACE
        =================================================== */
        <section
          className="card"
          style={{
            padding: "24px 24px 20px",
            borderRadius: 15,
            border: "1px solid #e0e7ff",
          }}
        >
          {/* AI Identity Banner */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              paddingBottom: 16,
              marginBottom: 18,
              borderBottom: "1px solid #f1f5f9",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <div
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: 8,
                  background: "#4f46e5",
                  color: "#ffffff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <Bot size={18} />
              </div>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 16,
                    fontWeight: 700,
                    color: "#1e1b4b",
                  }}
                >
                  LectaAI Lecture Assistant
                </h2>
                <p
                  style={{
                    margin: "2px 0 0",
                    fontSize: 12,
                    color: "#6366f1",
                    fontWeight: 500,
                  }}
                >
                  Transcript-grounded conversational assistant
                </p>
              </div>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {aiQuota.remaining !== null && (
                <div
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    padding: "4px 10px",
                    borderRadius: 6,
                    background:
                      aiQuota.remaining === 0 ? "#fef2f2" : "#f0fdf4",
                    border:
                      aiQuota.remaining === 0
                        ? "1px solid #fecaca"
                        : "1px solid #bbf7d0",
                    color: aiQuota.remaining === 0 ? "#b91c1c" : "#15803d",
                    fontSize: 12,
                    fontWeight: 600,
                  }}
                >
                  <Clock size={12} />
                  <span>
                    {aiQuota.remaining} / {aiQuota.limit} questions left today
                  </span>
                </div>
              )}

              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "4px 9px",
                  borderRadius: 6,
                  background: "#e0e7ff",
                  color: "#3730a3",
                  fontSize: 11,
                  fontWeight: 600,
                }}
              >
                <Sparkles size={12} />
                <span>Grounded Answers</span>
              </div>
            </div>
          </div>

          {/* AI Chat History */}
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 16,
              minHeight: 320,
              maxHeight: 520,
              overflowY: "auto",
              paddingRight: 6,
            }}
          >
            {aiMessages.map((message) => (
              <div
                key={message.id}
                style={{
                  display: "flex",
                  justifyContent:
                    message.type === "user" ? "flex-end" : "flex-start",
                }}
              >
                {message.type === "user" ? (
                  <div
                    style={{
                      maxWidth: "75%",
                      padding: "12px 16px",
                      borderRadius: "16px 16px 4px 16px",
                      background: "#2563eb",
                      color: "#ffffff",
                      fontSize: 14,
                      lineHeight: 1.6,
                      boxShadow: "0 2px 8px rgba(37, 99, 235, 0.15)",
                    }}
                  >
                    <div
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        color: "rgba(255, 255, 255, 0.75)",
                        marginBottom: 4,
                        textTransform: "uppercase",
                        letterSpacing: "0.05em",
                      }}
                    >
                      You
                    </div>
                    <p style={{ margin: 0 }}>{message.text}</p>
                  </div>
                ) : (
                  <div
                    style={{
                      maxWidth: "82%",
                      borderRadius: "16px 16px 16px 4px",
                      background: message.isError ? "#fef2f2" : "#f8fafc",
                      border: message.isError
                        ? "1px solid #fecaca"
                        : "1px solid #e2e8f0",
                      padding: "14px 18px",
                      color: message.isError ? "#991b1b" : "#1e293b",
                      boxShadow: "0 2px 8px rgba(15, 39, 79, 0.04)",
                    }}
                  >
                    {/* AI Header */}
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        marginBottom: 8,
                      }}
                    >
                      <div
                        style={{
                          width: 22,
                          height: 22,
                          borderRadius: "50%",
                          background: message.isError ? "#ef4444" : "#4f46e5",
                          color: "#ffffff",
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                        }}
                      >
                        {message.isError ? (
                          <AlertCircle size={13} />
                        ) : (
                          <Bot size={13} />
                        )}
                      </div>
                      <span
                        style={{
                          fontSize: 12,
                          fontWeight: 700,
                          color: message.isError ? "#991b1b" : "#4338ca",
                        }}
                      >
                        {message.isError ? "AI Error" : "LectaAI Assistant"}
                      </span>
                      <span
                        style={{
                          fontSize: 10,
                          fontWeight: 700,
                          textTransform: "uppercase",
                          letterSpacing: "0.06em",
                          padding: "2px 6px",
                          borderRadius: 4,
                          background: message.isError ? "#fee2e2" : "#e0e7ff",
                          color: message.isError ? "#b91c1c" : "#3730a3",
                        }}
                      >
                        {message.isError ? "Notice" : "AI"}
                      </span>
                    </div>

                    <p
                      style={{
                        margin: 0,
                        fontSize: 14,
                        lineHeight: 1.7,
                        whiteSpace: "pre-wrap",
                      }}
                    >
                      {message.text}
                    </p>

                    {message.isNoContext ? (
                      <div
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 5,
                          marginTop: 10,
                          paddingTop: 8,
                          borderTop: "1px solid #edf2f7",
                          color: "#d97706",
                          fontSize: 11,
                          fontWeight: 500,
                        }}
                      >
                        <HelpCircle size={12} />
                        <span>No matching lecture context found</span>
                      </div>
                    ) : message.referenced ? (
                      <div
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 5,
                          marginTop: 10,
                          paddingTop: 8,
                          borderTop: "1px solid #edf2f7",
                          color: "#64748b",
                          fontSize: 11,
                        }}
                      >
                        <Sparkles size={12} color="#6366f1" />
                        <span>Referenced from retrieved lecture context</span>
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
            ))}

            {isAiLoading && (
              <div style={{ display: "flex", justifyContent: "flex-start" }}>
                <div
                  style={{
                    borderRadius: "16px 16px 16px 4px",
                    background: "#f8fafc",
                    border: "1px solid #e2e8f0",
                    padding: "12px 18px",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 10,
                    color: "#475569",
                    fontSize: 13,
                  }}
                >
                  <RefreshCw
                    size={14}
                    className="animate-spin"
                    color="#4f46e5"
                  />
                  <span>LectaAI is reviewing the lecture transcript...</span>
                </div>
              </div>
            )}
          </div>

          {/* Daily Limit Warning Banner */}
          {aiQuota.remaining === 0 && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                marginTop: 16,
                padding: "12px 16px",
                borderRadius: 10,
                background: "#fffbeb",
                border: "1px solid #fde68a",
                color: "#92400e",
                fontSize: 13,
                lineHeight: 1.5,
              }}
            >
              <AlertCircle size={18} style={{ flexShrink: 0, color: "#d97706" }} />
              <div>
                <strong>Daily question limit reached:</strong> You have reached your limit of {aiQuota.limit || 15} AI questions for today. Your quota resets at {aiQuota.resetsAt || "00:00 UTC"}. You can still submit questions directly to your lecturer via the &quot;Ask Course Lecturer&quot; tab above!
              </div>
            </div>
          )}

          {/* AI Input Form */}
          <form
            onSubmit={askAI}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              marginTop: 16,
              paddingTop: 16,
              borderTop: "1px solid #e2e8f0",
            }}
          >
            <input
              type="text"
              value={aiQuestion}
              disabled={isAiLoading || aiQuota.remaining === 0}
              onChange={(e) => setAiQuestion(e.target.value)}
              placeholder={
                aiQuota.remaining === 0
                  ? "Daily question limit reached (resets at 00:00 UTC). Ask lecturer above instead."
                  : "Ask LectaAI anything about this lecture's concepts or transcript..."
              }
              aria-label="Ask AI about this lecture"
              style={{
                flex: 1,
                minHeight: 46,
                padding: "10px 14px",
                border: "1px solid #dce1e8",
                borderRadius: 10,
                outline: "none",
                color: "#1e293b",
                background: aiQuota.remaining === 0 ? "#f8fafc" : "#ffffff",
                fontSize: 14,
                boxShadow: "0 1px 2px rgba(0,0,0,0.04)",
                cursor: aiQuota.remaining === 0 ? "not-allowed" : "text",
              }}
            />

            <button
              type="submit"
              disabled={
                !aiQuestion.trim() || isAiLoading || aiQuota.remaining === 0
              }
              style={{
                minWidth: 100,
                minHeight: 46,
                padding: "9px 18px",
                border: "none",
                borderRadius: 10,
                background: "#4f46e5",
                color: "#ffffff",
                fontSize: 13,
                fontWeight: 600,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 7,
                cursor:
                  aiQuestion.trim() &&
                  !isAiLoading &&
                  aiQuota.remaining !== 0
                    ? "pointer"
                    : "not-allowed",
                opacity:
                  aiQuestion.trim() &&
                  !isAiLoading &&
                  aiQuota.remaining !== 0
                    ? 1
                    : 0.6,
                boxShadow: "0 2px 6px rgba(79, 70, 229, 0.25)",
                transition: "all 0.15s ease",
              }}
            >
              {isAiLoading ? (
                <>
                  <RefreshCw size={14} className="animate-spin" />
                  <span>Thinking...</span>
                </>
              ) : (
                <>
                  <Sparkles size={15} />
                  <span>Ask AI</span>
                </>
              )}
            </button>
          </form>
        </section>
      ) : (
        /* ===================================================
           ASK LECTURER INTERFACE
        =================================================== */
        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          {/* Doubt Submission Card */}
          <section
            className="card"
            style={{
              padding: "24px 24px 22px",
              borderRadius: 15,
              border: "1px solid #cbd5e1",
              background: "#ffffff",
            }}
          >
            {/* Lecturer Identity Header */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                marginBottom: 6,
              }}
            >
              <div
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: 8,
                  background: "#0f274f",
                  color: "#ffffff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <GraduationCap size={18} />
              </div>
              <h2
                style={{
                  margin: 0,
                  fontSize: 17,
                  fontWeight: 700,
                  color: "#0f274f",
                }}
              >
                Submit a Doubt to Course Lecturer
              </h2>
            </div>

            {/* Clear human lecturer notice */}
            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                marginTop: 10,
                marginBottom: 16,
                padding: "10px 14px",
                borderRadius: 8,
                background: "#f0f4f9",
                border: "1px solid #dce4ee",
                color: "#334155",
                fontSize: 13,
                lineHeight: 1.5,
              }}
            >
              <Info
                size={16}
                color="#0f274f"
                style={{ marginTop: 2, flexShrink: 0 }}
              />
              <span>
                <strong>Direct Faculty Communication:</strong> Doubts are
                reviewed and answered directly by your instructor, not an
                automated AI bot. Answers will be published below once the
                lecturer has reviewed your question.
              </span>
            </div>

            {doubtSuccess && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  padding: "10px 14px",
                  borderRadius: 8,
                  background: "#ecfdf5",
                  border: "1px solid #a7f3d0",
                  color: "#065f46",
                  fontSize: 13,
                  fontWeight: 500,
                  marginBottom: 16,
                }}
              >
                <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
                <span>{doubtSuccess}</span>
              </div>
            )}

            {doubtError && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  padding: "10px 14px",
                  borderRadius: 8,
                  background: "#fef2f2",
                  border: "1px solid #fecaca",
                  color: "#991b1b",
                  fontSize: 13,
                  fontWeight: 500,
                  marginBottom: 16,
                }}
              >
                <AlertCircle size={16} style={{ flexShrink: 0 }} />
                <span>{doubtError}</span>
              </div>
            )}

            {/* Doubt Submission Form */}
            <form onSubmit={submitDoubt}>
              <textarea
                rows={3}
                value={doubtQuestion}
                disabled={isDoubtSubmitting}
                onChange={(e) => setDoubtQuestion(e.target.value)}
                placeholder="Ask a doubt to your lecturer in detail (e.g. concept clarification, formula, or timestamp)..."
                aria-label="Describe your doubt for the lecturer"
                style={{
                  width: "100%",
                  padding: "12px 14px",
                  border: "1px solid #dce1e8",
                  borderRadius: 10,
                  outline: "none",
                  color: "#1e293b",
                  background: "#ffffff",
                  fontSize: 14,
                  lineHeight: 1.5,
                  resize: "vertical",
                  boxSizing: "border-box",
                  fontFamily: "inherit",
                }}
              />

              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginTop: 12,
                  flexWrap: "wrap",
                  gap: 10,
                }}
              >
                <span style={{ fontSize: 12, color: "#64748b" }}>
                  Please formulate your doubt clearly to receive a helpful response.
                </span>

                <button
                  type="submit"
                  disabled={!doubtQuestion.trim() || isDoubtSubmitting}
                  style={{
                    minHeight: 42,
                    padding: "8px 20px",
                    border: "none",
                    borderRadius: 9,
                    background: "#0f274f",
                    color: "#ffffff",
                    fontSize: 13,
                    fontWeight: 600,
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 7,
                    cursor:
                      doubtQuestion.trim() && !isDoubtSubmitting
                        ? "pointer"
                        : "not-allowed",
                    opacity:
                      doubtQuestion.trim() && !isDoubtSubmitting ? 1 : 0.6,
                    boxShadow: "0 2px 6px rgba(15, 39, 79, 0.18)",
                    transition: "all 0.15s ease",
                  }}
                >
                  {isDoubtSubmitting ? (
                    <>
                      <RefreshCw size={14} className="animate-spin" />
                      <span>Submitting Doubt...</span>
                    </>
                  ) : (
                    <>
                      <Send size={15} />
                      <span>Submit Doubt to Faculty</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </section>

          {/* Submitted Doubts Section */}
          <section
            className="card"
            style={{
              padding: "24px 24px 22px",
              borderRadius: 15,
            }}
          >
            {/* Doubts List Header */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: 12,
                marginBottom: 18,
                paddingBottom: 14,
                borderBottom: "1px solid #f1f5f9",
              }}
            >
              <div>
                <h3
                  style={{
                    margin: 0,
                    fontSize: 17,
                    fontWeight: 700,
                    color: "#0f274f",
                  }}
                >
                  Your Submitted Doubts
                </h3>
                <p
                  style={{
                    margin: "3px 0 0",
                    color: "#64748b",
                    fontSize: 13,
                  }}
                >
                  Track your questions and view responses posted by your instructor.
                </p>
              </div>

              <div style={{ display: "flex", gap: 8 }}>
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    padding: "4px 10px",
                    borderRadius: 9999,
                    background: "#fffbeb",
                    color: "#b45309",
                    fontSize: 12,
                    fontWeight: 700,
                    border: "1px solid #fde68a",
                  }}
                >
                  <Clock size={13} />
                  {pendingCount} Pending
                </span>
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    padding: "4px 10px",
                    borderRadius: 9999,
                    background: "#ecfdf5",
                    color: "#065f46",
                    fontSize: 12,
                    fontWeight: 700,
                    border: "1px solid #a7f3d0",
                  }}
                >
                  <CheckCircle2 size={13} />
                  {answeredCount} Answered
                </span>
              </div>
            </div>

            {/* Doubts Cards */}
            {doubts.length === 0 ? (
              <div
                style={{
                  textAlign: "center",
                  padding: "36px 20px",
                  color: "#64748b",
                }}
              >
                <HelpCircle
                  size={36}
                  style={{ margin: "0 auto 10px", color: "#94a3b8" }}
                />
                <h4
                  style={{
                    margin: "0 0 4px",
                    fontSize: 15,
                    fontWeight: 700,
                    color: "#0f274f",
                  }}
                >
                  No doubts submitted yet
                </h4>
                <p style={{ margin: 0, fontSize: 13, color: "#64748b" }}>
                  Have a question for your professor? Use the form above to submit your doubt.
                </p>
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                {doubts.map((doubt) => {
                  const isUnread = isDoubtUnread(doubt, studentId, seenDoubtIds);

                  return (
                    <div
                      key={doubt.id}
                      id={`doubt-${doubt.id}`}
                      style={{
                        borderRadius: 12,
                        border: isUnread
                          ? "2px solid #10b981"
                          : "1px solid #e2e8f0",
                        background: isUnread ? "#fcfdfc" : "#ffffff",
                        padding: "20px 22px",
                        boxShadow: isUnread
                          ? "0 4px 18px rgba(16, 185, 129, 0.15)"
                          : "0 2px 8px rgba(15, 39, 79, 0.04)",
                        transition: "all 0.2s ease",
                      }}
                    >
                      {/* Header Row: Doubt ID + Date + Status Pill */}
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          flexWrap: "wrap",
                          gap: 10,
                          marginBottom: 12,
                          paddingBottom: 10,
                          borderBottom: "1px solid #f1f5f9",
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 8,
                          }}
                        >
                          <span
                            style={{
                              fontSize: 12,
                              fontWeight: 700,
                              color: "#475569",
                              textTransform: "uppercase",
                              letterSpacing: "0.05em",
                            }}
                          >
                            Doubt #{doubt.id}
                          </span>
                          {doubt.created_at && (
                            <span style={{ fontSize: 12, color: "#94a3b8" }}>
                              • Submitted {formatDate(doubt.created_at)}
                            </span>
                          )}
                        </div>

                        {/* Status Badges & Mark Seen Action */}
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          {isUnread && (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 4,
                                padding: "3px 8px",
                                borderRadius: 9999,
                                background: "#10b981",
                                color: "#ffffff",
                                fontSize: 11,
                                fontWeight: 700,
                                letterSpacing: "0.04em",
                              }}
                            >
                              <Sparkles size={11} />
                              NEW
                            </span>
                          )}

                          {doubt.status === "answered" ? (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 5,
                                padding: "4px 10px",
                                borderRadius: 9999,
                                background: "#ecfdf5",
                                color: "#065f46",
                                fontSize: 12,
                                fontWeight: 700,
                                border: "1px solid #a7f3d0",
                              }}
                            >
                              <CheckCircle2 size={13} />
                              Answered by Faculty
                            </span>
                          ) : (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 5,
                                padding: "4px 10px",
                                borderRadius: 9999,
                                background: "#fffbeb",
                                color: "#b45309",
                                fontSize: 12,
                                fontWeight: 700,
                                border: "1px solid #fde68a",
                              }}
                            >
                              <Clock size={13} />
                              Pending Faculty Review
                            </span>
                          )}

                          {isUnread && (
                            <button
                              type="button"
                              onClick={() => handleMarkDoubtSeen(doubt.id)}
                              title="Mark this answer as seen"
                              style={{
                                padding: "3px 8px",
                                borderRadius: 6,
                                background: "#f0fdf4",
                                border: "1px solid #bbf7d0",
                                color: "#166534",
                                fontSize: 11,
                                fontWeight: 600,
                                cursor: "pointer",
                              }}
                            >
                              Mark as seen
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Student Question */}
                      <div style={{ marginBottom: 16 }}>
                        <div
                          style={{
                            fontSize: 11,
                            fontWeight: 700,
                            color: "#64748b",
                            textTransform: "uppercase",
                            letterSpacing: "0.06em",
                            marginBottom: 4,
                          }}
                        >
                          Your Question:
                        </div>
                        <p
                          style={{
                            margin: 0,
                            fontSize: 15,
                            fontWeight: 500,
                            color: "#1e293b",
                            lineHeight: 1.6,
                          }}
                        >
                          {doubt.question}
                        </p>
                      </div>

                      {/* Faculty Answer Section */}
                      {doubt.status === "answered" && doubt.answer ? (
                        <div
                          style={{
                            borderRadius: 10,
                            background: "#f0fdf4",
                            border: "1px solid #bbf7d0",
                            padding: "14px 16px",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: 6,
                              marginBottom: 6,
                              color: "#166534",
                              fontSize: 13,
                              fontWeight: 700,
                            }}
                          >
                            <GraduationCap size={16} />
                            <span>Faculty Answer</span>
                            {doubt.answered_at && (
                              <span
                                style={{
                                  fontSize: 11,
                                  fontWeight: 500,
                                  color: "#15803d",
                                  marginLeft: "auto",
                                }}
                              >
                                {formatDate(doubt.answered_at)}
                              </span>
                            )}
                          </div>
                          <p
                            style={{
                              margin: 0,
                              color: "#14532d",
                              fontSize: 14,
                              lineHeight: 1.6,
                            }}
                          >
                            {doubt.answer}
                          </p>
                        </div>
                      ) : (
                        <div
                          style={{
                            borderRadius: 10,
                            background: "#f8fafc",
                            border: "1px dashed #cbd5e1",
                            padding: "12px 16px",
                            display: "flex",
                            alignItems: "center",
                            gap: 10,
                          }}
                        >
                          <Clock
                            size={16}
                            style={{ color: "#d97706", flexShrink: 0 }}
                          />
                          <span
                            style={{
                              fontSize: 13,
                              color: "#64748b",
                              lineHeight: 1.5,
                            }}
                          >
                            Awaiting faculty response. Your course instructor has
                            received this doubt and will provide an answer here.
                          </span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

/* =========================================================
   TAB STYLES
========================================================= */

const tabContainerStyle = {
  display: "inline-flex",
  alignItems: "center",
  gap: 3,
  padding: 4,
  borderRadius: 12,
  background: "#eef1f5",
};

const tabStyle = {
  minHeight: 36,
  padding: "7px 14px",
  border: "none",
  borderRadius: 9,
  background: "transparent",
  color: "#53657d",
  fontSize: 13,
  fontWeight: 500,
  cursor: "pointer",
};

const activeTabStyle = {
  ...tabStyle,
  background: "#ffffff",
  color: "#0f274f",
  fontWeight: 600,
  boxShadow: "0 1px 4px rgba(15, 39, 79, 0.12)",
};
