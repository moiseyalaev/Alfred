import { useEffect, useState } from 'react'
import { isOutdated } from './pageScript'

const RETRY_MS = 5000
const EVERY_MS = 5 * 60 * 1000

const ownScript = document.querySelector('script[type="module"][src]')?.src

// Alfred's version, whether this page is older than Alfred, and whether the bridge has loaded Home
// Assistant's areas and devices. Checked again when someone returns to the page, because Home Assistant's
// phone app can keep it open for days.
export default function useStatus() {
  const [status, setStatus] = useState({ version: null, registryAvailable: true, isOutdated: false })

  useEffect(() => {
    let cancelled = false
    let timer

    const check = async () => {
      clearTimeout(timer)
      let ready = false
      try {
        const response = await fetch('api/status')
        if (!response.ok) throw new Error(`status ${response.status}`)
        const data = await response.json()
        ready = data.registry_available === true
        if (!cancelled) {
          setStatus({
            version: data.version,
            registryAvailable: data.registry_available !== false,
            isOutdated: isOutdated(ownScript, data.page),
          })
        }
      } catch {
        // Backend unreachable: a different problem, so leave the banners as they are
      }
      clearTimeout(timer) // another check may have started meanwhile
      if (!cancelled) timer = setTimeout(check, ready ? EVERY_MS : RETRY_MS)
    }

    const onVisible = () => { if (!document.hidden) check() }
    check()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  return status
}
