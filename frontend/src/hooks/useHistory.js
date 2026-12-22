import { useState, useCallback, useEffect } from 'react'

async function request(url, options) {
  const resp = await fetch(url, options)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
  return data
}

const entryUrl = (entry) => `/api/history/${entry.kind}/${encodeURIComponent(entry.entry_id)}`

/**
 * Saved versions of automations and scripts.
 *
 * `entries` lists everything with history. Opening one loads its `versions`
 * (newest first) and `status`: "live", "deleted" or "unknown" (HA unreachable).
 */
export default function useHistory() {
  const [entries, setEntries] = useState(null)
  const [entry, setEntry] = useState(null)
  const [versions, setVersions] = useState(null)
  const [status, setStatus] = useState(null)
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState(null)
  const [isRestoring, setIsRestoring] = useState(false)

  useEffect(() => {
    let current = true
    request('/api/history')
      .then(data => { if (current) setEntries(data.entries) })
      .catch(err => { if (current) setError(err.message) })
    return () => { current = false }
  }, [])

  // Load the opened entry; a slow reply for one the user has left is ignored
  useEffect(() => {
    if (!entry) return
    let current = true
    request(entryUrl(entry))
      .then(data => {
        if (!current) return
        setVersions(data.versions)
        setStatus(data.status)
      })
      .catch(err => { if (current) setError(err.message) })
    return () => { current = false }
  }, [entry])

  const open = useCallback((next) => {
    setVersions(null)
    setStatus(null)
    setDetail(null)
    setError(null)
    setEntry(next)
  }, [])

  const toggleVersion = useCallback(async (id) => {
    setError(null)
    if (detail?.id === id) {
      setDetail(null)
      return
    }
    try {
      setDetail(await request(`/api/version/${id}`))
    } catch (err) {
      setError(err.message)
    }
  }, [detail])

  const restore = useCallback(async (id) => {
    setError(null)
    setIsRestoring(true)
    try {
      await request('/api/version/restore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version_id: id }),
      })
      const data = await request(entryUrl(entry))
      setVersions(data.versions)
      setStatus(data.status)
      setDetail(null)
      return true
    } catch (err) {
      setError(`Could not restore: ${err.message}`)
      return false
    } finally {
      setIsRestoring(false)
    }
  }, [entry])

  return { entries, entry, versions, status, detail, error, isRestoring, open, toggleVersion, restore }
}
