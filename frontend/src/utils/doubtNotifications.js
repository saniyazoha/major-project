/**
 * Utility for managing student doubt seen/unseen notification state in localStorage.
 * Isolates seen states per student ID so accounts never leak across users.
 */

const STORAGE_PREFIX = "lecta_seen_doubts_";

/**
 * Retrieve the set of seen doubt IDs for a student.
 * @param {string|number} studentId
 * @returns {Set<number>}
 */
export function getSeenDoubtIds(studentId) {
  if (!studentId) return new Set();
  try {
    const raw = localStorage.getItem(`${STORAGE_PREFIX}${studentId}`);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return new Set(parsed.map(Number));
    }
    return new Set();
  } catch (err) {
    console.warn("Failed to load seen doubt IDs from localStorage:", err);
    return new Set();
  }
}

/**
 * Mark a single doubt as seen for a student.
 * @param {number} doubtId
 * @param {string|number} studentId
 */
export function markDoubtAsSeen(doubtId, studentId) {
  if (!doubtId || !studentId) return;
  try {
    const seen = getSeenDoubtIds(studentId);
    seen.add(Number(doubtId));
    localStorage.setItem(
      `${STORAGE_PREFIX}${studentId}`,
      JSON.stringify(Array.from(seen)),
    );
  } catch (err) {
    console.warn("Failed to save seen doubt ID to localStorage:", err);
  }
}

/**
 * Mark multiple doubts as seen for a student.
 * @param {Array<number>} doubtIds
 * @param {string|number} studentId
 */
export function markDoubtsAsSeen(doubtIds, studentId) {
  if (!Array.isArray(doubtIds) || doubtIds.length === 0 || !studentId) return;
  try {
    const seen = getSeenDoubtIds(studentId);
    doubtIds.forEach((id) => seen.add(Number(id)));
    localStorage.setItem(
      `${STORAGE_PREFIX}${studentId}`,
      JSON.stringify(Array.from(seen)),
    );
  } catch (err) {
    console.warn("Failed to save seen doubt IDs to localStorage:", err);
  }
}

/**
 * Check whether a doubt is answered and unread by the student.
 * A pending doubt is NEVER unread (no answer exists yet).
 * An answered doubt is unread only if its ID is NOT in seen set.
 * @param {object} doubt
 * @param {string|number} studentId
 * @param {Set<number>} [preloadedSeenSet]
 * @returns {boolean}
 */
export function isDoubtUnread(doubt, studentId, preloadedSeenSet = null) {
  if (!doubt || (doubt.status || "").toLowerCase() !== "answered") {
    return false;
  }
  const seenSet = preloadedSeenSet || getSeenDoubtIds(studentId);
  return !seenSet.has(Number(doubt.id));
}

/**
 * Filter an array of doubts down to unread answered doubts for a student.
 * @param {Array<object>} doubts
 * @param {string|number} studentId
 * @returns {Array<object>}
 */
export function getUnreadAnsweredDoubts(doubts, studentId) {
  if (!Array.isArray(doubts) || doubts.length === 0 || !studentId) {
    return [];
  }
  const seenSet = getSeenDoubtIds(studentId);
  return doubts.filter((d) => isDoubtUnread(d, studentId, seenSet));
}

