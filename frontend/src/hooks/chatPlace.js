/*
 * What a reader had at the top of the chat: a message, and how far it was scrolled. Not in pixels from
 * the start, because messages above can have another height next time. `rows` are the messages as
 * { top, height }.
 */

export function placeAt(scrollTop, rows) {
  const index = Math.max(rows.findLastIndex(row => row.top <= scrollTop), 0)
  return { isFollowing: false, index, offset: scrollTop - rows[index].top }
}

/** Where to scroll to, or null for the end. */
export function topOf({ isFollowing, index, offset }, rows) {
  const row = rows[index]
  if (isFollowing || !row) return null
  return Math.max(row.top + Math.min(offset, row.height), 0) // the message may be shorter now
}

export function readChatPlace(stored) {
  try {
    const { isFollowing, index, offset } = JSON.parse(stored)
    if (isFollowing === false && Number.isInteger(index) && Number.isFinite(offset)) return { isFollowing, index, offset }
  } catch { /* nothing usable */ }
  return { isFollowing: true }
}
