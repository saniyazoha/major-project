import { useEffect, useMemo, useRef, useState } from "react";
import { Search, Bell, CircleHelp, LogOut, CheckCheck } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { apiClient } from "../../api/client";
import { useAuthContext } from "../../context/AuthContext";
import { formatDisplayName, getUserInitials } from "../../utils/helpers";
import {
  getFacultySeenDoubtIds,
  markFacultyDoubtAsSeen,
  markFacultyDoubtsAsSeen,
  isFacultyDoubtUnread,
} from "../../utils/facultyDoubtNotifications";

function formatTimeAgo(isoString) {
  if (!isoString) return "";
  try {
    const diffMs = Date.now() - new Date(isoString).getTime();
    const diffMins = Math.floor(diffMs / 60000);
    if (diffMins < 1) return "Just now";
    if (diffMins < 60) return `${diffMins}m ago`;
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours}h ago`;
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays < 7) return `${diffDays}d ago`;
    return new Date(isoString).toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
    });
  } catch {
    return isoString;
  }
}

function Header({ role }) {
  const navigate = useNavigate();
  const { user, logout } = useAuthContext();
  const facultyId = user?.id || user?.username || "default";

  const [doubts, setDoubts] = useState([]);
  const [seenDoubtIds, setSeenDoubtIds] = useState(() =>
    role === "faculty" ? getFacultySeenDoubtIds(facultyId) : new Set(),
  );
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const dropdownRef = useRef(null);

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  const userDisplayName = formatDisplayName(
    user?.name || user?.username,
    role === "faculty" ? "Faculty" : "Student",
  );
  const initials = getUserInitials(user, role);

  // Synchronize seen set when faculty user identity changes
  useEffect(() => {
    if (role === "faculty") {
      setSeenDoubtIds(getFacultySeenDoubtIds(facultyId));
    }
  }, [role, facultyId]);

  // Periodic polling for faculty doubts
  useEffect(() => {
    if (role !== "faculty" || !facultyId) return;

    let isMounted = true;

    const fetchDoubts = async () => {
      try {
        const data = await apiClient.get("/faculty/doubts");
        if (isMounted && Array.isArray(data)) {
          setDoubts(data);
        }
      } catch (err) {
        // Safe logging, do not corrupt state or show misleading unread count
        console.debug("Silent faculty doubts poll notice:", err?.message);
      }
    };

    fetchDoubts();

    const interval = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      fetchDoubts();
    }, 20000);

    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [role, facultyId]);

  // Close dropdown on click outside
  useEffect(() => {
    if (!isDropdownOpen) return;
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setIsDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isDropdownOpen]);

  // Filter unread doubts
  const unreadDoubts = useMemo(() => {
    if (role !== "faculty") return [];
    return doubts.filter((d) => isFacultyDoubtUnread(d, facultyId, seenDoubtIds));
  }, [role, doubts, facultyId, seenDoubtIds]);

  const unreadCount = unreadDoubts.length;

  const handleNotificationClick = (doubt) => {
    if (doubt?.id) {
      markFacultyDoubtAsSeen(doubt.id, facultyId);
      setSeenDoubtIds((prev) => new Set([...prev, Number(doubt.id)]));
    }
    setIsDropdownOpen(false);
    if (doubt?.lecture_id) {
      navigate(`/faculty/lectures/${doubt.lecture_id}/doubts/${doubt.id}`);
    }
  };

  const handleMarkAllAsRead = (e) => {
    if (e) e.stopPropagation();
    const ids = unreadDoubts.map((d) => d.id);
    markFacultyDoubtsAsSeen(ids, facultyId);
    setSeenDoubtIds((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(Number(id)));
      return next;
    });
  };

  return (
    <header
      className="app-header"
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: 20,
      }}
    >
      {/* =========================
          SEARCH
      ========================= */}

      <div
        style={{
          width: "100%",
          maxWidth: 560,
          position: "relative",
        }}
      >
        <Search
          size={19}
          style={{
            position: "absolute",
            left: 16,
            top: "50%",
            transform: "translateY(-50%)",
            color: "#667085",
            pointerEvents: "none",
          }}
        />

        <input
          type="text"
          placeholder="Search lectures, transcripts..."
          aria-label="Search lectures and transcripts"
          style={{
            width: "100%",
            height: 42,
            padding: "0 16px 0 44px",
            border: "1px solid #dfe4ec",
            borderRadius: 999,
            background: "#f7f9fc",
            color: "#102a4c",
            fontSize: 14,
            outline: "none",
          }}
        />
      </div>

      {/* =========================
          HEADER ACTIONS
      ========================= */}

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          flexShrink: 0,
        }}
      >
        {/* Notification Bell with Badge & Popover Dropdown */}
        <div style={{ position: "relative" }} ref={dropdownRef}>
          <button
            type="button"
            aria-label={
              role === "faculty" && unreadCount > 0
                ? `Notifications (${unreadCount} unread student doubt${unreadCount > 1 ? "s" : ""})`
                : "Notifications"
            }
            title={
              role === "faculty" && unreadCount > 0
                ? `${unreadCount} unread student doubt${unreadCount > 1 ? "s" : ""}`
                : "Notifications"
            }
            onClick={() => {
              if (role === "faculty") {
                setIsDropdownOpen((prev) => !prev);
              }
            }}
            style={{
              width: 36,
              height: 36,
              border: "none",
              background: isDropdownOpen ? "#edf2f7" : "transparent",
              color: "#102a4c",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              borderRadius: 8,
              cursor: "pointer",
              position: "relative",
              transition: "background 0.15s ease",
            }}
          >
            <Bell size={19} />
            {role === "faculty" && unreadCount > 0 && (
              <span
                style={{
                  position: "absolute",
                  top: 2,
                  right: 2,
                  background: "#e53e3e",
                  color: "#ffffff",
                  fontSize: 10,
                  fontWeight: 700,
                  minWidth: 17,
                  height: 17,
                  borderRadius: 999,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  padding: "0 4px",
                  border: "2px solid #ffffff",
                  lineHeight: 1,
                  boxShadow: "0 1px 3px rgba(0,0,0,0.15)",
                }}
              >
                {unreadCount > 99 ? "99+" : unreadCount}
              </span>
            )}
          </button>

          {/* Faculty Doubt Notifications Dropdown */}
          {role === "faculty" && isDropdownOpen && (
            <div
              style={{
                position: "absolute",
                top: 44,
                right: 0,
                width: 380,
                maxHeight: 480,
                background: "#ffffff",
                borderRadius: 12,
                boxShadow: "0 10px 25px -5px rgba(0, 0, 0, 0.15), 0 8px 10px -6px rgba(0, 0, 0, 0.1)",
                border: "1px solid #e2e8f0",
                zIndex: 1000,
                display: "flex",
                flexDirection: "column",
                overflow: "hidden",
              }}
            >
              {/* Dropdown Header */}
              <div
                style={{
                  padding: "14px 18px",
                  borderBottom: "1px solid #edf2f7",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  background: "#f8fafc",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 14, fontWeight: 700, color: "#102a4c" }}>
                    Student Doubts
                  </span>
                  {unreadCount > 0 && (
                    <span
                      style={{
                        background: "#fee2e2",
                        color: "#dc2626",
                        fontSize: 11,
                        fontWeight: 700,
                        padding: "1px 7px",
                        borderRadius: 999,
                      }}
                    >
                      {unreadCount} new
                    </span>
                  )}
                </div>
                {unreadCount > 0 && (
                  <button
                    type="button"
                    onClick={handleMarkAllAsRead}
                    style={{
                      border: "none",
                      background: "transparent",
                      color: "#4f46e5",
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: "pointer",
                      padding: "2px 6px",
                      borderRadius: 4,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                    }}
                  >
                    <CheckCheck size={14} />
                    <span>Mark all read</span>
                  </button>
                )}
              </div>

              {/* Notification List */}
              <div
                style={{
                  overflowY: "auto",
                  maxHeight: 380,
                }}
              >
                {doubts.length === 0 ? (
                  <div
                    style={{
                      padding: "36px 20px",
                      textAlign: "center",
                      color: "#64748b",
                      fontSize: 13,
                    }}
                  >
                    No student doubts yet. Questions asked on your lectures will appear here.
                  </div>
                ) : (
                  doubts.map((doubt) => {
                    const isUnread = isFacultyDoubtUnread(doubt, facultyId, seenDoubtIds);
                    return (
                      <div
                        key={doubt.id}
                        onClick={() => handleNotificationClick(doubt)}
                        style={{
                          padding: "12px 16px",
                          borderBottom: "1px solid #f1f5f9",
                          background: isUnread ? "#f0f7ff" : "#ffffff",
                          cursor: "pointer",
                          transition: "background 0.15s ease",
                          display: "flex",
                          flexDirection: "column",
                          gap: 5,
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: 8,
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                            {isUnread && (
                              <span
                                style={{
                                  width: 7,
                                  height: 7,
                                  borderRadius: "50%",
                                  background: "#2563eb",
                                  flexShrink: 0,
                                }}
                              />
                            )}
                            <span
                              style={{
                                fontSize: 13,
                                fontWeight: 700,
                                color: "#1e293b",
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                                whiteSpace: "nowrap",
                              }}
                            >
                              {doubt.lecture_title || `Lecture #${doubt.lecture_id}`}
                            </span>
                          </div>
                          <span
                            style={{
                              fontSize: 10,
                              fontWeight: 700,
                              textTransform: "uppercase",
                              padding: "2px 6px",
                              borderRadius: 4,
                              background: doubt.status === "answered" ? "#dcfce7" : "#fef3c7",
                              color: doubt.status === "answered" ? "#15803d" : "#b45309",
                              flexShrink: 0,
                            }}
                          >
                            {doubt.status === "answered" ? "Answered" : "Pending"}
                          </span>
                        </div>

                        <p
                          style={{
                            margin: 0,
                            fontSize: 12,
                            color: "#475569",
                            lineHeight: 1.4,
                            overflow: "hidden",
                            display: "-webkit-box",
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: "vertical",
                          }}
                        >
                          {doubt.question}
                        </p>

                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            marginTop: 2,
                            fontSize: 11,
                            color: "#94a3b8",
                          }}
                        >
                          <span>{doubt.student_name ? `${doubt.student_name}` : "Student"}</span>
                          <span>{formatTimeAgo(doubt.created_at)}</span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>

        {/* Help */}

        <button
          type="button"
          aria-label="Help"
          title="Help"
          style={{
            width: 36,
            height: 36,
            border: "none",
            background: "transparent",
            color: "#102a4c",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            borderRadius: 8,
            cursor: "pointer",
          }}
        >
          <CircleHelp size={19} />
        </button>

        {/* Profile */}

        <div
          title={userDisplayName}
          style={{
            width: 40,
            height: 40,
            borderRadius: "50%",
            background: "#173b6d",
            color: "#ffffff",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 12,
            fontWeight: 700,
          }}
        >
          {initials}
        </div>

        {/* Logout */}

        <button
          type="button"
          onClick={handleLogout}
          title="Logout"
          style={{
            height: 38,
            padding: "0 14px",
            border: "1px solid #dfe4ec",
            borderRadius: 8,
            background: "#ffffff",
            color: "#102a4c",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 7,
            fontSize: 13,
            fontWeight: 600,
            cursor: "pointer",
          }}
        >
          <LogOut size={17} />

          <span>Logout</span>
        </button>
      </div>
    </header>
  );
}

export default Header;
