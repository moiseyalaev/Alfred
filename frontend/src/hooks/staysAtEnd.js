// Close enough to the end to mean "keep me there"
const NEAR_END = 40

/**
 * Whether a chat should keep following its end after it moved from `lastTop` to where `box` is now.
 * Alfred only ever scrolls down, so a move up is the reader's, unless the text got shorter:
 * then the box is still at its end.
 */
export default function staysAtEnd(isFollowing, lastTop, { scrollTop, scrollHeight, clientHeight }) {
  const below = scrollHeight - clientHeight - scrollTop
  if (below <= 1) return true
  if (scrollTop < lastTop) return false
  return isFollowing || (scrollTop > lastTop && below <= NEAR_END)
}
