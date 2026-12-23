import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import request, { sendJson } from './request'
import { expectedState } from './deviceControls'

const EVERY_MS = 3000
const ASK_MS = 120000 // like the backend's PENDING_TTL_SECONDS for the chat
const LOGBOOK_MS = 1500 // Home Assistant writes a change down a moment after it happens

/**
 * The home as Home Assistant has it now, and the way to change it.
 * `asking` is what the person has to confirm first, such as opening the garage.
 */
export default function useHome({ isShown, withActivity }) {
  const [home, setHome] = useState(null)
  const [readError, setReadError] = useState(null)
  const [pressError, setPressError] = useState(null)
  const [expected, setExpected] = useState({}) // by entity id, until Home Assistant answers
  const [asking, setAsking] = useState(null)
  const [changes, setChanges] = useState(null)
  const latest = useRef(0)

  const refresh = useCallback(async () => {
    const number = ++latest.current
    try {
      const data = await request('api/home')
      if (number !== latest.current) return // a newer request is on its way
      setHome(data)
      setReadError(null)
    } catch (err) {
      if (number === latest.current) setReadError(err.message)
    }
  }, [])

  useEffect(() => {
    if (!isShown) return
    let timer
    let stopped = false
    const tick = async () => {
      clearTimeout(timer)
      if (!document.hidden) await refresh()
      if (!stopped) timer = setTimeout(tick, EVERY_MS)
    }
    const onVisible = () => { if (!document.hidden) tick() }
    tick()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [isShown, refresh])

  // Read what happened again whenever something did
  const states = home?.rooms.flatMap(r => r.devices.map(d => `${d.id}=${d.state}`)).join()
  useEffect(() => {
    if (!withActivity || !isShown || states === undefined) return
    let stopped = false
    const read = () => request('api/activity')
      .then(data => { if (!stopped) setChanges(data.changes) })
      .catch(err => console.warn('Could not read what happened:', err))
    const timer = setTimeout(read, LOGBOOK_MS)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [states, withActivity, isShown])

  const press = useCallback(async (ids, service, data = {}) => {
    setAsking(null)
    setPressError(null)
    const guess = expectedState(service, data)
    const isStateful = !ids[0].startsWith('scene.')
    if (isStateful) setExpected(prev => ({ ...prev, ...Object.fromEntries(ids.map(id => [id, guess])) }))
    let problem = null
    try {
      const answer = await sendJson('POST', 'api/devices', { entity_ids: ids, service, data })
      if (answer.confirm) setAsking(answer.confirm)
      else problem = answer.problem
    } catch (err) {
      problem = err.message
    }
    await refresh()
    setExpected(prev => Object.fromEntries(Object.entries(prev).filter(([id, value]) => !ids.includes(id) || value !== guess)))
    if (problem) setPressError(problem)
  }, [refresh])

  // The backend forgets the question then too
  useEffect(() => {
    if (!asking) return
    const timer = setTimeout(() => setAsking(null), ASK_MS)
    return () => clearTimeout(timer)
  }, [asking])

  const answer = useCallback(async (approve) => {
    setAsking(null)
    if (!approve) return
    let problem = null
    try {
      problem = (await sendJson('POST', 'api/confirm', { id: asking.id })).problem
    } catch (err) {
      problem = err.message
    }
    await refresh()
    setPressError(problem)
  }, [asking, refresh])

  const rooms = useMemo(() => home?.rooms.map(room => ({
    ...room, devices: room.devices.map(d => expected[d.id] ? { ...d, ...expected[d.id] } : d),
  })), [home, expected])

  return {
    rooms, scenes: home?.scenes ?? [], isNight: home?.is_night ?? true,
    readError, pressError, changes, asking, answer, press, refresh,
  }
}
