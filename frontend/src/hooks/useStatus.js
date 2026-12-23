import { useEffect, useState } from 'react'

const RETRY_MS = 5000

// Alfred's version, and whether the bridge has loaded Home Assistant's areas and devices. The bridge
// keeps them once loaded, so this rechecks only until they are available.
export default function useStatus() {
  const [status, setStatus] = useState({ version: null, registryAvailable: true })

  useEffect(() => {
    let cancelled = false
    let timer

    const check = async () => {
      let ready = false
      try {
        const response = await fetch('api/status')
        const data = await response.json()
        ready = data.registry_available === true
        if (!cancelled) setStatus({ version: data.version, registryAvailable: data.registry_available !== false })
      } catch {
        // Backend unreachable: a different problem, so leave the banner as it is
      }
      if (!cancelled && !ready) timer = setTimeout(check, RETRY_MS)
    }

    check()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [])

  return status
}
