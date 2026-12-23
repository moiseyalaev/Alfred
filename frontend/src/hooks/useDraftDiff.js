import { useEffect, useState } from 'react'

const TYPING_PAUSE = 300

/**
 * What a draft would change in Home Assistant: { rows, added, removed }, { error }, or null while
 * loading. The backend compares, since only it knows how the draft would be saved.
 * A new `refresh` value reads Home Assistant again.
 */
export default function useDraftDiff({ enabled, id, kind, yaml, refresh }) {
  const [result, setResult] = useState(null)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    const load = async () => {
      let diff
      try {
        const resp = await fetch('api/diff', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, kind, yaml }),
          signal: controller.signal,
        })
        const data = await resp.json()
        if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
        const count = (type) => data.rows.filter(row => row.type === type).length
        diff = { rows: data.rows, added: count('added'), removed: count('removed') }
      } catch (err) {
        diff = { error: err.message }
      }
      if (!controller.signal.aborted) setResult({ id, kind, diff })
    }
    const timer = setTimeout(load, TYPING_PAUSE)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [enabled, id, kind, yaml, refresh])

  // The previous comparison stays up while a new one loads, unless it was for another entry
  return enabled && result?.id === id && result.kind === kind ? result.diff : null
}
