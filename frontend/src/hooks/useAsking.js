import { useCallback, useEffect, useState } from 'react'
import { sendJson, Unreachable } from './request'

const ASK_MS = 120000 // like the backend's PENDING_TTL_SECONDS

export const DONE = 'done'
export const ASKED = 'asked'
export const NOT_DONE = 'not done'
export const UNKNOWN = 'unknown'

/**
 * Sends what a control does to the backend. `asking` is what the person has to confirm
 * first, such as opening the garage. `onDone` runs after every answer. `send` returns how it
 * went: DONE, NOT_DONE, ASKED when they have to confirm it first, or UNKNOWN when no answer
 * came, so it may have been done.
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
    let outcome = NOT_DONE
    try {
      const answer = await sendJson('POST', url, body)
      if (answer.confirm) {
        setAsking(answer.confirm)
        outcome = ASKED
      } else {
        problem = answer.problem
        if (!problem) outcome = DONE
      }
    } catch (err) {
      problem = err.message
      if (err instanceof Unreachable) outcome = UNKNOWN
    }
    await onDone()
    setError(problem)
    return outcome
  }, [onDone])

  const answer = useCallback((approve) => {
    if (approve) return send('api/confirm', { id: asking.id })
    setAsking(null)
  }, [asking, send])

  const clearError = useCallback(() => setError(null), [])

  return { asking, error, clearError, send, answer }
}
