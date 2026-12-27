import { useCallback, useState } from 'react'
import { readPlace } from './lastPlace'

/**
 * Home Assistant closes the app's page whenever another part of it is opened, so this remembers
 * the place for the next time. Only while the browser tab or Home Assistant's own app stays open:
 * a fresh start begins at home. Returns [where they were, remember a new place].
 */
export default function useLastPlace(userId, isAdmin) {
  const key = `alfred-place-${userId}`
  const [place] = useState(() => readPlace(sessionStorage.getItem(key), isAdmin))
  const remember = useCallback((now) => sessionStorage.setItem(key, JSON.stringify(now)), [key])
  return [place, remember]
}
