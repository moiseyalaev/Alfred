import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import request from './request'
import useAsking from './useAsking'
import { expectedState, stillToDo } from './deviceControls'

const EVERY_MS = 3000
const FOR_NOW_MS = 60000 // what is usual changes with the time of day
const LOGBOOK_MS = [1500, 7000] // Home Assistant writes changes down every 5 seconds, unless it is set to do so at once

/** The home as Home Assistant has it now, and the way to change it. */
export default function useHome({ isShown, isAdmin }) {
  const [home, setHome] = useState(null)
  const [readError, setReadError] = useState(null)
  const [expected, setExpected] = useState({}) // by entity id, until Home Assistant answers
  const [changes, setChanges] = useState(null)
  const [forNow, setForNow] = useState([])
  const latest = useRef(0)

  const refresh = useCallback(async () => {
    const number = ++latest.current
    try {
      const data = await request('api/home')
      if (number !== latest.current) return // a newer request is on its way
      setHome(prev => JSON.stringify(prev) === JSON.stringify(data) ? prev : data) // mostly nothing changed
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
    if (!isAdmin || !isShown || states === undefined) return
    let stopped = false
    const read = () => request('api/activity')
      .then(data => { if (!stopped) setChanges(data.changes) })
      .catch(err => console.warn('Could not read what happened:', err))
    const timers = LOGBOOK_MS.map(ms => setTimeout(read, ms))
    return () => {
      stopped = true
      timers.forEach(clearTimeout)
    }
  }, [states, isAdmin, isShown])

  useEffect(() => {
    if (!isAdmin || !isShown || states === undefined) return
    let stopped = false
    const read = () => {
      if (document.hidden) return
      request('api/for-now')
        .then(data => { if (!stopped) setForNow(data.rows) })
        .catch(err => console.warn('Could not read what to do now:', err))
    }
    read()
    const timer = setInterval(read, FOR_NOW_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [states, isAdmin, isShown])

  const { asking, answer, send, error: pressError } = useAsking(refresh)
  // Something they asked for aloud, through Home Assistant's voice assistant
  const askedAloud = asking ? null : home?.asking
  const answerAloud = useCallback(
    approve => send('api/confirm', { id: askedAloud.id, approve }), [askedAloud, send])
  const press = useCallback(async (ids, service, data = {}) => {
    const guess = expectedState(service, data)
    const isStateful = !ids[0].startsWith('scene.')
    if (isStateful) setExpected(prev => ({ ...prev, ...Object.fromEntries(ids.map(id => [id, guess])) }))
    await send('api/devices', { entity_ids: ids, service, data })
    setExpected(prev => Object.fromEntries(Object.entries(prev).filter(([id, value]) => !ids.includes(id) || value !== guess)))
  }, [send])

  const rooms = useMemo(() => home?.rooms.map(room => ({
    ...room, devices: room.devices.map(d => expected[d.id] ? { ...d, ...expected[d.id] } : d),
  })), [home, expected])

  return {
    forNow: rooms ? stillToDo(forNow, rooms) : [],
    rooms, scenes: home?.scenes ?? [], isNight: home?.is_night ?? true, weather: home?.weather ?? null,
    readError, pressError, changes, press, refresh,
    asking: asking ?? askedAloud, answer: askedAloud ? answerAloud : answer,
  }
}
