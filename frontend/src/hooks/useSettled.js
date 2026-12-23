import { useEffect, useRef, useState } from 'react'

/**
 * A value that changes on every step of a slider but is only sent once the hand rests.
 * Returns [the value to show, change].
 */
export default function useSettled(value, onSettle, delay) {
  const [moving, setMoving] = useState(null)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])

  const change = (next) => {
    setMoving(next)
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      await onSettle(next)
      setMoving(current => current === next ? null : current)
    }, delay)
  }
  return [moving ?? value, change]
}
