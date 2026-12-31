import { useCallback, useEffect, useRef, useState } from 'react'
import request, { sendJson } from './request'
import useAsking from './useAsking'

const EVERY_MS = 20000

function useList(path, key) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const latest = useRef(0)
  const refresh = useCallback(async () => {
    const number = ++latest.current
    try {
      const fresh = await request(path)
      if (number !== latest.current) return
      setData(fresh)
      setError(null)
    } catch (err) {
      if (number === latest.current) setError(err.message)
    }
  }, [path])
  return { list: data?.[key] ?? null, data, error, refresh }
}

/**
 * Every automation, connection and idea, for admins. The automations are read when the app opens too,
 * for the number of problems next to the tab.
 */
export default function useWorkshop({ isShown, isAllowed }) {
  const { refresh: refreshAutomations, ...automations } = useList('api/workshop', 'automations')
  const { refresh: refreshConnections, ...connections } = useList('api/connections', 'connections')
  const { refresh: refreshIdeas, ...ideas } = useList('api/ideas', 'ideas')
  const [ideasError, setIdeasError] = useState(null)
  const refresh = useCallback(
    () => Promise.all([refreshAutomations(), refreshConnections()]), [refreshAutomations, refreshConnections])
  const { asking, answer, send, error } = useAsking(refresh)

  useEffect(() => {
    if (isAllowed) refreshAutomations()
  }, [isAllowed, isShown, refreshAutomations])
  useEffect(() => {
    if (isAllowed && isShown) {
      refreshConnections()
      refreshIdeas()
    }
  }, [isAllowed, isShown, refreshConnections, refreshIdeas])

  // Something can be found, break or run while someone is looking at the lists
  useEffect(() => {
    if (!isAllowed || !isShown) return
    const look = () => { if (!document.hidden) refresh() }
    const timer = setInterval(look, EVERY_MS)
    document.addEventListener('visibilitychange', look)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', look)
    }
  }, [isAllowed, isShown, refresh])

  // The first look reads ten days, which can take minutes
  const isLooking = Boolean(ideas.data?.is_looking)
  useEffect(() => {
    if (!isAllowed || !isShown || !isLooking) return
    const timer = setInterval(refreshIdeas, 3000)
    return () => clearInterval(timer)
  }, [isAllowed, isShown, isLooking, refreshIdeas])

  const changeIdeas = async (method, path = '', body = undefined) => {
    setIdeasError(null)
    try {
      await sendJson(method, `api/ideas${path}`, body)
    } catch (err) {
      setIdeasError(err.message)
    }
    await refreshIdeas()
  }

  const ideasNow = { ...ideas, error: ideasError ?? ideas.error }
  return {
    automations, connections, ideas: ideasNow, improvements: { ...ideasNow, list: ideas.data?.improvements ?? null }, changeIdeas, asking, answer, error, refresh,
    problems: automations.list?.filter(a => a.problem && a.is_on).length ?? 0,
    turn: (automation, isOn) => send('api/devices', { entity_ids: [automation.entity_id], service: isOn ? 'turn_on' : 'turn_off' }),
    repair: (repair) => send('api/repairs', repair),
  }
}
