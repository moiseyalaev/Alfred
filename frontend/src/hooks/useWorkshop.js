import { useCallback, useEffect, useRef, useState } from 'react'
import request from './request'
import useAsking from './useAsking'

function useList(path, key) {
  const [list, setList] = useState(null)
  const [error, setError] = useState(null)
  const latest = useRef(0)
  const refresh = useCallback(async () => {
    const number = ++latest.current
    try {
      const data = await request(path)
      if (number !== latest.current) return
      setList(data[key])
      setError(null)
    } catch (err) {
      if (number === latest.current) setError(err.message)
    }
  }, [path, key])
  return { list, error, refresh }
}

/**
 * Every automation and connection, for admins. The automations are read when the app opens too,
 * for the number of problems next to the tab.
 */
export default function useWorkshop({ isShown, isAllowed }) {
  const { refresh: refreshAutomations, ...automations } = useList('api/workshop', 'automations')
  const { refresh: refreshConnections, ...connections } = useList('api/connections', 'connections')
  const refresh = useCallback(
    () => Promise.all([refreshAutomations(), refreshConnections()]), [refreshAutomations, refreshConnections])
  const { asking, answer, send, error } = useAsking(refresh)

  useEffect(() => {
    if (isAllowed) refreshAutomations()
  }, [isAllowed, isShown, refreshAutomations])
  useEffect(() => {
    if (isAllowed && isShown) refreshConnections()
  }, [isAllowed, isShown, refreshConnections])

  return {
    automations, connections, asking, answer, error, refresh,
    problems: automations.list?.filter(a => a.problem && a.is_on).length ?? 0,
    turn: (automation, isOn) => send('api/devices', { entity_ids: [automation.entity_id], service: isOn ? 'turn_on' : 'turn_off' }),
    repair: (repair) => send('api/repairs', repair),
  }
}
