import { useCallback, useEffect, useState } from 'react'
import request, { SIGNED_OUT, sendJson } from './request'

/**
 * Who is signed in. `status` is null while loading, then
 * { user, needs_setup, home_assistant_login }.
 */
export default function useAuth() {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)

  const refresh = useCallback(() => {
    setError(null)
    return request('api/auth/status').then(setStatus).catch(err => setError(err.message))
  }, [])

  useEffect(() => {
    let current = true
    request('api/auth/status')
      .then(data => { if (current) setStatus(data) })
      .catch(err => { if (current) setError(err.message) })

    // The login ended, e.g. because an admin changed the role or password
    const onSignedOut = () => setStatus(prev => prev && { ...prev, user: null })
    window.addEventListener(SIGNED_OUT, onSignedOut)
    return () => {
      current = false
      window.removeEventListener(SIGNED_OUT, onSignedOut)
    }
  }, [])

  const setUser = useCallback((user) => {
    setStatus(prev => ({ ...prev, user, needs_setup: false }))
  }, [])

  const signIn = useCallback(async (form) => {
    setUser((await sendJson('POST', 'api/auth/login', form)).user)
  }, [setUser])

  const setUp = useCallback(async (form) => {
    setUser((await sendJson('POST', 'api/auth/setup', form)).user)
  }, [setUser])

  const signOut = useCallback(async () => {
    await sendJson('POST', 'api/auth/logout', {})
    setUser(null)
  }, [setUser])

  return { status, error, refresh, setUser, signIn, setUp, signOut }
}
