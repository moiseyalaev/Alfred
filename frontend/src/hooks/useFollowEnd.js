import { useCallback, useEffect, useRef } from 'react'
import staysAtEnd from './staysAtEnd'

/**
 * Keeps a chat scrolled to its end while a reply comes in, until the reader scrolls up.
 * Scrolling back down to the end, or sending something, follows it again.
 * Returns [ref for the scrolling element, jump to the end now].
 */
export default function useFollowEnd({ messages, isLoading, isStreaming }) {
  const box = useRef(null)
  const isFollowing = useRef(true)
  const lastTop = useRef(0)
  const messageCount = useRef(0)

  const look = useCallback(() => {
    isFollowing.current = staysAtEnd(isFollowing.current, lastTop.current, box.current)
    lastTop.current = box.current.scrollTop
  }, [])

  // The chat and the home screen take turns showing the conversation, each in its own element
  const ref = useCallback((element) => {
    if (!element) return
    box.current = element
    isFollowing.current = true
    lastTop.current = element.scrollTop
    element.addEventListener('scroll', look, { passive: true })
    return () => {
      element.removeEventListener('scroll', look)
      if (box.current === element) box.current = null
    }
  }, [look])

  const follow = useCallback((behavior) => {
    if (!box.current) return
    look() // the reader may have moved since the last scroll event
    if (isFollowing.current) box.current.scrollTo({ top: box.current.scrollHeight, behavior })
  }, [look])

  const jumpToEnd = useCallback(() => {
    isFollowing.current = true
    box.current?.scrollTo({ top: box.current.scrollHeight })
  }, [])

  // Something was sent. Must come before the next effect, which scrolls to it
  useEffect(() => {
    if (!isLoading) return
    isFollowing.current = true
    if (box.current) lastTop.current = box.current.scrollTop
  }, [isLoading])

  // Not in the effect below: every word is a new `messages`, which would start the timer over
  useEffect(() => {
    if (!isStreaming) return
    const id = setInterval(() => follow('instant'), 80)
    return () => clearInterval(id)
  }, [isStreaming, follow])

  useEffect(() => {
    if (messages.length > messageCount.current) follow('smooth')
    messageCount.current = messages.length
  }, [messages, follow])

  return [ref, jumpToEnd]
}
