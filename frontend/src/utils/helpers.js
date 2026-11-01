export function noop() {}

export function clamp(n, min = 0, max = 100) {
  return Math.max(min, Math.min(max, n));
}

/**
 * Format user name with title-casing and clean spacing.
 * E.g., "keerti" -> "Keerti", "demofaculty" -> "Demofaculty", "dr. alan turing" -> "Dr. Alan Turing"
 */
export function formatDisplayName(rawName, fallback = "User") {
  if (!rawName || typeof rawName !== "string") return fallback;
  const trimmed = rawName.trim();
  if (!trimmed) return fallback;
  return trimmed
    .split(/\s+/)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

/**
 * Extract up to 2 uppercase initials from user identity.
 */
export function getUserInitials(user, role = "student") {
  const name = user?.name || user?.username || "";
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  if (parts.length === 1 && parts[0].length >= 2) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  if (parts.length === 1 && parts[0].length === 1) {
    return parts[0].toUpperCase();
  }
  return role === "faculty" ? "FC" : "ST";
}
