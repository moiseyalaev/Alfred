import { useEffect, useLayoutEffect, useRef, useState } from 'react'

const TAKES_MS = 380
const ease = (t) => 1 - (1 - t) ** 3
const between = (a, b, share) => Object.fromEntries(Object.keys(b).map(k => [k, a[k] + (b[k] - a[k]) * share]))

/** `target`, an object of numbers. When `key` changes, it moves there; otherwise it is there at once. */
export default function useGlide(target, key) {
  const shown = useRef(target)
  const last = useRef(key)
  const [from, setFrom] = useState(null)
  const [share, setShare] = useState(1)

  useLayoutEffect(() => {
    if (last.current === key) return
    last.current = key
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    setFrom(shown.current)
    setShare(0)
    let frame
    let start
    const step = (now) => {
      start ??= now
      const done = Math.min(1, (now - start) / TAKES_MS)
      setShare(done)
      if (done < 1) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [key])

  const now = from && share < 1 ? between(from, target, ease(share)) : target
  useEffect(() => { shown.current = now })
  return now
}
