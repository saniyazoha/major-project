import { useEffect } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { RefreshCw, AlertCircle } from "lucide-react";
import { useAuthContext } from "../context/AuthContext";
import { TOKEN_KEY } from "../api/client";

function ProtectedRoute({ children, role }) {
  const location = useLocation();
  const {
    user,
    isAuthenticated,
    isLoading,
    sessionError,
    retrySessionValidation,
    logout,
  } = useAuthContext();

  const token = localStorage.getItem(TOKEN_KEY);
  const activeRole = user?.role;

  useEffect(() => {
    const handlePageShow = () => {
      const currentToken = localStorage.getItem(TOKEN_KEY);
      if (!currentToken) {
        window.location.replace("/login");
      }
    };

    window.addEventListener("pageshow", handlePageShow);
    window.addEventListener("popstate", handlePageShow);

    return () => {
      window.removeEventListener("pageshow", handlePageShow);
      window.removeEventListener("popstate", handlePageShow);
    };
  }, []);

  // 1. While restoring/validating session, do not redirect prematurely
  if (isLoading) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          background: "#f8fafc",
          color: "#64748b",
        }}
      >
        <RefreshCw size={28} className="animate-spin" style={{ color: "#2f76d2" }} />
        <span style={{ fontSize: 14, fontWeight: 500 }}>Restoring session...</span>
      </div>
    );
  }

  // 2. F-02: Backend unreachable / 5xx error during session restoration
  // Cached profile alone never grants access; show explicit retry state
  if (sessionError) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          padding: 24,
          background: "#f8fafc",
          color: "#0f274f",
        }}
      >
        <div
          style={{
            maxWidth: 440,
            width: "100%",
            background: "#ffffff",
            borderRadius: 16,
            padding: "32px 28px",
            boxShadow: "0 10px 30px rgba(15, 39, 79, 0.08)",
            border: "1px solid #e2e8f0",
            textAlign: "center",
          }}
        >
          <div
            style={{
              width: 52,
              height: 52,
              borderRadius: "50%",
              background: "#fee2e2",
              color: "#dc2626",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              margin: "0 auto 16px",
            }}
          >
            <AlertCircle size={26} />
          </div>
          <h2
            style={{
              margin: "0 0 8px",
              fontSize: 20,
              fontWeight: 700,
              color: "#0f274f",
            }}
          >
            Unable to Verify Session
          </h2>
          <p
            style={{
              margin: "0 0 24px",
              fontSize: 14,
              color: "#64748b",
              lineHeight: 1.5,
            }}
          >
            {sessionError}
          </p>
          <div
            style={{
              display: "flex",
              gap: 12,
              justifyContent: "center",
            }}
          >
            <button
              type="button"
              onClick={retrySessionValidation}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                padding: "10px 20px",
                borderRadius: 8,
                background: "#1f6feb",
                color: "#ffffff",
                border: "none",
                fontWeight: 600,
                fontSize: 14,
                cursor: "pointer",
              }}
            >
              <RefreshCw size={16} />
              Retry Connection
            </button>
            <button
              type="button"
              onClick={logout}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                padding: "10px 20px",
                borderRadius: 8,
                background: "#f1f5f9",
                color: "#475569",
                border: "1px solid #cbd5e1",
                fontWeight: 600,
                fontSize: 14,
                cursor: "pointer",
              }}
            >
              Log Out
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ==========================================
  // 3. NOT LOGGED IN (Missing token or unauthenticated)
  // ==========================================
  if (!token || !isAuthenticated || !user) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  // ==========================================
  // 4. WRONG ROLE
  // ==========================================
  if (role && activeRole !== role) {
    if (activeRole === "faculty") {
      return <Navigate to="/faculty/dashboard" replace />;
    }

    if (activeRole === "student") {
      return <Navigate to="/student/dashboard" replace />;
    }

    // Unknown role
    return <Navigate to="/login" replace />;
  }

  // ==========================================
  // 5. AUTHENTICATED + CORRECT ROLE
  // ==========================================
  return children;
}

export default ProtectedRoute;
