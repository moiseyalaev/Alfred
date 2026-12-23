import { useCallback, useEffect, useState } from 'react'
import { sendJson } from './request'

const ASK_MS = 120000 // like the backend's PENDING_TTL_SECONDS

/**
 * Sends what a control does to the backend. `asking` is what the person has to confirm
 * first, such as opening the garage. `onDone` runs after every answer.
 */
export default function useAsking(onDone) {
  const [asking, setAsking] = useState(null)
  const [error, setError] = useState(null)

  // The backend forgets the question then too
  useEffect(() => {
    if (!asking) return
    const timer = setTimeout(() => setAsking(null), ASK_MS)
    return () => clearTimeout(timer)
  }, [asking])

  const send = useCallback(async (url, body) => {
    setAsking(null)
    setError(null)
    let problem = null
    try {
      const answer = await sendJson('POST', url, body)
      if (answer.confirm) setAsking(answer.confirm)
      else problem = answer.problem
    } catch (err) {
      problem = err.message
    }
    await onDone()
    setError(problem)
  }, [onDone])

  const answer = useCallback((approve) => {
    if (approve) return send('api/confirm', { id: asking.id })
    setAsking(null)
  }, [asking, send])

  return { asking, error, send, answer }
}
