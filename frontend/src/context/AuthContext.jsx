import { createContext, useContext, useState, useEffect, useRef, useCallback } from "react";
import { apiClient, TOKEN_KEY, clearAuthToken } from "../api/client";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // F-02: Do not treat user as authenticated until verified by backend
  const [user, setUser] = useState(null);

  const [isLoading, setIsLoading] = useState(() => {
    try {
      const token = localStorage.getItem(TOKEN_KEY);
      const savedUser = localStorage.getItem("lectAIUser");
      return Boolean(token && savedUser);
    } catch {
      return false;
    }
  });

  const [sessionError, setSessionError] = useState(null);

  // F-01: Track active validation requests to eliminate race conditions
  const validationRequestIdRef = useRef(0);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const validateSession = useCallback(async () => {
    const currentToken = localStorage.getItem(TOKEN_KEY);
    const savedUserRaw = localStorage.getItem("lectAIUser");

    if (!currentToken || !savedUserRaw) {
      clearAuthToken();
      if (isMountedRef.current) {
        setUser(null);
        setIsLoading(false);
        setSessionError(null);
      }
      return;
    }

    let parsedUser;
    try {
      parsedUser = JSON.parse(savedUserRaw);
    } catch {
      clearAuthToken();
      if (isMountedRef.current) {
        setUser(null);
        setIsLoading(false);
        setSessionError(null);
      }
      return;
    }

    const role = parsedUser?.role;
    const verifyEndpoint =
      role === "faculty" ? "/auth/faculty/me" : "/auth/student/me";

    // F-01: Assign monotonic request ID to track this specific in-flight validation
    const requestId = ++validationRequestIdRef.current;

    if (isMountedRef.current) {
      setIsLoading(true);
      setSessionError(null);
    }

    try {
      const profile = await apiClient.get(verifyEndpoint);

      // F-01 Race Condition Guard:
      // Verify:
      // 1. Component is still mounted
      // 2. This request has not been superseded by a newer validation or login
      // 3. The token in localStorage still matches the EXACT token used to initiate validation
      const tokenInStorage = localStorage.getItem(TOKEN_KEY);
      if (
        !isMountedRef.current ||
        requestId !== validationRequestIdRef.current ||
        !tokenInStorage ||
        tokenInStorage !== currentToken
      ) {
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

      setUser(verifiedUser);
      setSessionError(null);
    } catch (err) {
      const tokenInStorage = localStorage.getItem(TOKEN_KEY);
      if (
        !isMountedRef.current ||
        requestId !== validationRequestIdRef.current ||
        (tokenInStorage && tokenInStorage !== currentToken)
      ) {
        return;
      }

      // Invalid, expired token, or access forbidden -> wipe session completely
      if (err?.status === 401 || err?.status === 403) {
        clearAuthToken();
        setUser(null);
        setSessionError(null);
        setIsLoading(false);
      } else {
        // F-02: Temporary network failure (status 0) or server error (status >= 500)
        // DO NOT treat user as authenticated using cached profile.
        // Keep token in localStorage for retrying once connection recovers.
        setUser(null);
        const isNetwork = !err?.status || err?.status === 0;
        setSessionError(
          isNetwork
            ? "Unable to reach the authentication server. Please check your network connection."
            : `Authentication server returned error (${err?.status || 500}). Please try again.`,
        );
      }
    } finally {
      if (
        isMountedRef.current &&
        requestId === validationRequestIdRef.current &&
        localStorage.getItem(TOKEN_KEY) === currentToken
      ) {
        setIsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    validateSession();

    const handleAuthCleared = () => {
      // Invalidate any in-flight request
      validationRequestIdRef.current++;
      if (isMountedRef.current) {
        setUser(null);
        setIsLoading(false);
        setSessionError(null);
      }
    };
    window.addEventListener("lectai:auth_cleared", handleAuthCleared);

    return () => {
      window.removeEventListener("lectai:auth_cleared", handleAuthCleared);
    };
  }, [validateSession]);

  const login = async (username, password, role) => {
    // Invalidate any prior in-flight validation requests
    validationRequestIdRef.current++;

    const endpoint =
      role === "faculty" ? "/auth/faculty/login" : "/auth/student/login";

    const payload =
      role === "faculty"
        ? { username, password }
        : { roll_no: username, password };

    try {
      const response = await apiClient.post(endpoint, payload);

      if (!response || !response.access_token) {
        return {
          success: false,
          message: "Invalid response received from authentication server.",
        };
      }

      const userData = {
        id: response.user_id,
        username: response.username,
        name: response.name,
        role: response.role,
        email: response.email || null,
        rollno: response.rollno || null,
      };

      // Persist real JWT token and user metadata
      localStorage.setItem(TOKEN_KEY, response.access_token);
      localStorage.setItem("lectAIUser", JSON.stringify(userData));
      localStorage.setItem("isAuthenticated", "true");
      localStorage.setItem("role", response.role);
      localStorage.setItem("username", response.username);

      setUser(userData);
      setIsLoading(false);
      setSessionError(null);

      return {
        success: true,
        user: userData,
        data: response,
      };
    } catch (error) {
      const message =
        error?.message || "Invalid username, password, or role.";
      return {
        success: false,
        message,
      };
    }
  };

  const updateUser = (updates) => {
    setUser((prevUser) => {
      if (!prevUser) return prevUser;
      const updated = { ...prevUser, ...updates };
      try {
        localStorage.setItem("lectAIUser", JSON.stringify(updated));
        if (updated.username) localStorage.setItem("username", updated.username);
        if (updated.role) localStorage.setItem("role", updated.role);
      } catch (e) {
        // ignore storage errors
      }
      return updated;
    });
  };

  const logout = () => {
    // Invalidate any in-flight validation requests
    validationRequestIdRef.current++;
    clearAuthToken();
    setUser(null);
    setIsLoading(false);
    setSessionError(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        login,
        logout,
        updateUser,
        isAuthenticated: Boolean(user),
        isLoading,
        sessionError,
        retrySessionValidation: validateSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuthContext() {
  return useContext(AuthContext);
}
