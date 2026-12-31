import { useCallback, useEffect, useRef } from 'react'
import { placeAt, readChatPlace, topOf } from './chatPlace'
import staysAtEnd from './staysAtEnd'

/** Where each message starts and ends, in the coordinates of `scrollTop`. */
function rowsIn(box) {
  const start = box.getBoundingClientRect().top - box.scrollTop
  return Array.from(box.querySelectorAll('[data-message]'), row => {
    const { top, height } = row.getBoundingClientRect()
    return { top: top - start, height }
  })
}

/**
 * Keeps a chat scrolled to its end while a reply comes in, until the reader scrolls up.
 * Scrolling back down to the end, or sending something, follows it again. A chat that was hidden, or
 * became wider or narrower, shows what the reader had in view. At its end it stays there when the text box
 * below it grows. With a `key`, also after a reload.
 * Returns the ref for the scrolling element.
 */
export default function useFollowEnd({ messages, isLoading, isStreaming }, key = null) {
  const box = useRef(null)
  const place = useRef(null) // { isFollowing, and else the message at the top and how far it is scrolled }
  const lastTop = useRef(0)
  const isPlaced = useRef(false) // not while hidden: a browser may forget the scroll position then
  const messageCount = useRef(0)

  const keep = useCallback((next) => {
    place.current = next
    if (key) sessionStorage.setItem(key, JSON.stringify(next))
  }, [key])

  const look = useCallback(() => {
    const element = box.current
    if (!isPlaced.current || !element.clientHeight) return
    if (element.scrollTop === lastTop.current && !place.current.isFollowing) return // only put back
    const rows = rowsIn(element)
    if (!rows.length) return // the conversation is still loading
    const isFollowing = staysAtEnd(place.current.isFollowing, lastTop.current, element)
    lastTop.current = element.scrollTop
    keep(isFollowing ? { isFollowing } : placeAt(element.scrollTop, rows))
  }, [keep])

  const putBack = useCallback(() => {
    const element = box.current
    if (!element?.clientHeight) return
    place.current ??= readChatPlace(key && sessionStorage.getItem(key))
    const rows = rowsIn(element)
    if (rows.length) element.scrollTop = topOf(place.current, rows) ?? element.scrollHeight
    lastTop.current = element.scrollTop
    isPlaced.current = true
  }, [key])

  const ref = useCallback((element) => {
    if (!element) return
    box.current = element
    isPlaced.current = false
    let width = 0
    // Told before the browser paints, so nobody sees the chat move
    const observer = new ResizeObserver(() => {
      if (!element.clientHeight) isPlaced.current = false
      else if (!isPlaced.current || element.clientWidth !== width || place.current.isFollowing) putBack()
      width = element.clientWidth
    })
    observer.observe(element)
    element.addEventListener('scroll', look, { passive: true })
    return () => {
      observer.disconnect()
      element.removeEventListener('scroll', look)
      if (box.current === element) box.current = null
    }
  }, [look, putBack])

  const follow = useCallback((behavior) => {
    if (!box.current || !isPlaced.current) return
    look() // the reader may have moved since the last scroll event
    if (place.current.isFollowing) box.current.scrollTo({ top: box.current.scrollHeight, behavior })
  }, [look])

  // Something was sent. Must come before the next effects, which scroll to it.
  // Without messages it is only the conversation that is loading.
  const isSent = isLoading && messages.length > 0
  useEffect(() => {
    if (!isSent) return
    keep({ isFollowing: true })
    if (box.current) lastTop.current = box.current.scrollTop
  }, [isSent, keep])

  // Not in the effect below: every word is a new `messages`, which would start the timer over
  useEffect(() => {
    if (!isStreaming) return
    const id = setInterval(() => follow('instant'), 80)
    return () => {
      clearInterval(id)
      follow('instant') // the last words, and what shows only after them
    }
  }, [isStreaming, follow])

  useEffect(() => {
    if (messageCount.current === 0) putBack()
    else if (messages.length > messageCount.current) follow('smooth')
    messageCount.current = messages.length
  }, [messages, follow, putBack])

  return ref
}
