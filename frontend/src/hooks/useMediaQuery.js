import { useCallback, useSyncExternalStore } from 'react'

// Keep in sync with the max-width used in the CSS modules
export const PHONE_QUERY = '(max-width: 640px)'
export const TOUCH_QUERY = '(pointer: coarse)'

export default function useMediaQuery(query) {
  const subscribe = useCallback((onChange) => {
    const mql = window.matchMedia(query)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [query])

  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches)
}
