/**
 * Utility for managing faculty doubt notification state in localStorage.
 * Keeps seen notification IDs isolated per faculty account ID.
 */

const STORAGE_PREFIX = "lecta_faculty_seen_doubts_";

/**
 * Retrieve the set of seen doubt IDs for a faculty member.
 * @param {string|number} facultyId
 * @returns {Set<number>}
 */
export function getFacultySeenDoubtIds(facultyId) {
  if (!facultyId) return new Set();
  try {
    const raw = localStorage.getItem(`${STORAGE_PREFIX}${facultyId}`);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return new Set(parsed.map(Number));
    }
    return new Set();
  } catch (err) {
    console.warn("Failed to load seen faculty doubt IDs from localStorage:", err);
    return new Set();
  }
}

/**
 * Mark a single doubt as seen/read for a faculty member.
 * @param {number} doubtId
 * @param {string|number} facultyId
 */
export function markFacultyDoubtAsSeen(doubtId, facultyId) {
  if (!doubtId || !facultyId) return;
  try {
    const seen = getFacultySeenDoubtIds(facultyId);
    seen.add(Number(doubtId));
    localStorage.setItem(
      `${STORAGE_PREFIX}${facultyId}`,
      JSON.stringify(Array.from(seen)),
    );
  } catch (err) {
    console.warn("Failed to save seen faculty doubt ID to localStorage:", err);
  }
}

/**
 * Mark multiple doubts as seen/read for a faculty member.
 * @param {Array<number>} doubtIds
 * @param {string|number} facultyId
 */
export function markFacultyDoubtsAsSeen(doubtIds, facultyId) {
  if (!Array.isArray(doubtIds) || doubtIds.length === 0 || !facultyId) return;
  try {
    const seen = getFacultySeenDoubtIds(facultyId);
    doubtIds.forEach((id) => seen.add(Number(id)));
    localStorage.setItem(
      `${STORAGE_PREFIX}${facultyId}`,
      JSON.stringify(Array.from(seen)),
    );
  } catch (err) {
    console.warn("Failed to save seen faculty doubt IDs to localStorage:", err);
  }
}

/**
 * Check whether a doubt is unread for a faculty member.
 * An answered doubt is no longer unread.
 * A pending doubt is unread if its ID is NOT in the faculty member's seen set.
 * @param {object} doubt
 * @param {string|number} facultyId
 * @param {Set<number>} [preloadedSeenSet]
 * @returns {boolean}
 */
export function isFacultyDoubtUnread(doubt, facultyId, preloadedSeenSet = null) {
  if (!doubt || (doubt.status || "").toLowerCase() === "answered") {
    return false;
  }
  const seenSet = preloadedSeenSet || getFacultySeenDoubtIds(facultyId);
  return !seenSet.has(Number(doubt.id));
}

/**
 * Filter an array of doubts down to unread doubts for a faculty member.
 * @param {Array<object>} doubts
 * @param {string|number} facultyId
 * @returns {Array<object>}
 */
export function getUnreadFacultyDoubts(doubts, facultyId) {
  if (!Array.isArray(doubts) || doubts.length === 0 || !facultyId) {
    return [];
  }
  const seenSet = getFacultySeenDoubtIds(facultyId);
  return doubts.filter((d) => isFacultyDoubtUnread(d, facultyId, seenSet));
}

