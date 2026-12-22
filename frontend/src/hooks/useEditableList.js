import { useState, useCallback, useEffect } from 'react'

/**
 * Fetches the merged list of editable automations, scripts and scenes from the backend.
 * Returns { items, loading, error, refresh }.
 *
 * `items` is a flat array, each item: { id, name, kind, last_modified }
 * — sorted by last_modified desc (most-recently-changed first).
 */
export default function useEditableList(enabled) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const resp = await fetch('api/editable')
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      const merged = [
        ...data.automations.map(a => ({ id: a.id, name: a.alias || a.id, kind: 'automation', last_modified: a.last_modified })),
        ...data.scripts.map(s => ({ id: s.id, name: s.alias || s.id, kind: 'script', last_modified: s.last_modified })),
        ...data.scenes.map(s => ({ id: s.id, name: s.alias || s.id, kind: 'scene', last_modified: s.last_modified })),
      ]
      merged.sort((a, b) => (b.last_modified || '').localeCompare(a.last_modified || ''))
      setItems(merged)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (enabled) refresh()
  }, [enabled, refresh])

  return { items, loading, error, refresh }
}
