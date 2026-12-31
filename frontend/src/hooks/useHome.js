import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import request from './request'
import useAsking, { ASKED, NOT_DONE, UNKNOWN } from './useAsking'
import { expectedState, isEntry, stillToDo } from './deviceControls'
import { alsoChanged, settle } from './expectations'

const EVERY_MS = 3000
const FOR_NOW_MS = 60000 // what is usual changes with the time of day
const LOGBOOK_MS = [1500, 7000] // Home Assistant writes changes down every 5 seconds, unless it is set to do so at once

/** The home as Home Assistant has it now, and the way to change it. */
export default function useHome({ isShown, isAdmin }) {
  const [home, setHome] = useState(null)
  const [readError, setReadError] = useState(null)
  const [waiting, setWaiting] = useState({}) // by entity id, until Home Assistant reports it; see expectations.js
  const waitingNow = useRef(waiting)
  const lastRead = useRef(null)
  const shownNow = useRef([]) // the devices as they are on the screen, with what is still expected of them
  const [changes, setChanges] = useState(null)
  const [forNow, setForNow] = useState([])
  const latest = useRef(0)

  const refresh = useCallback(async () => {
    const number = ++latest.current
    const at = Date.now()
    try {
      const data = await request('api/home')
      if (number !== latest.current) return // a newer request is on its way
      lastRead.current = { at, devices: Object.fromEntries(data.rooms.flatMap(r => r.devices).map(d => [d.id, d])) }
      setHome(prev => JSON.stringify(prev) === JSON.stringify(data) ? prev : data) // mostly nothing changed
      setReadError(null)
    } catch (err) {
      if (number === latest.current) setReadError(err.message)
    }
  }, [])

  const { asking, answer, send, error: pressError, clearError } = useAsking(refresh)

  const change = useCallback((next) => {
    waitingNow.current = next
    setWaiting(next)
  }, [])
  const settleNow = useCallback(() => {
    if (!lastRead.current) return
    const { waiting: left, cameThrough } = settle(waitingNow.current, lastRead.current.devices, lastRead.current.at)
    if (left !== waitingNow.current) change(left)
    if (cameThrough) clearError()
  }, [change, clearError])

  useEffect(() => {
    if (!isShown) return
    let timer
    let stopped = false
    const tick = async () => {
      clearTimeout(timer)
      if (!document.hidden) await refresh()
      settleNow()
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
  }, [isShown, refresh, settleNow])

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

  const held = useRef(null) // the press that waits for their yes
  /** Send something, and show what it should lead to until Home Assistant reports it. */
  const sendExpecting = useCallback(async (ids, guess, isShownAtOnce, url, body) => {
    const show = () => change({
      ...waitingNow.current, ...Object.fromEntries(ids.map(id => [id, { guess, answeredAt: null, isUnknown: false }])),
    })
    if (isShownAtOnce) show()
    const outcome = await send(url, body)
    held.current = outcome === ASKED ? { ids, guess } : null
    const answeredAt = Date.now()
    change(Object.fromEntries(Object.entries(waitingNow.current).flatMap(([id, entry]) => {
      if (entry.guess !== guess) return [[id, entry]] // another press
      if (outcome === NOT_DONE || outcome === ASKED) return []
      return [[id, { guess, answeredAt, isUnknown: outcome === UNKNOWN }]]
    })))
    settleNow()
  }, [send, change, settleNow])

  const press = useCallback((ids, service, data = {}) => {
    const isStateful = !ids[0].startsWith('scene.')
    // Those are asked about first
    const isAsked = ids.some(id => id.startsWith('valve.') || (lastRead.current?.devices[id] && isEntry(lastRead.current.devices[id])))
    const guess = expectedState(service, data)
    const shown = Object.fromEntries(shownNow.current.map(d => [d.id, d]))
    return sendExpecting(isStateful ? alsoChanged(ids, guess, shown) : [], guess, !isAsked, 'api/devices', { entity_ids: ids, service, data })
  }, [sendExpecting])

  // Something they asked for aloud, through Home Assistant's voice assistant
  const askedAloud = asking ? null : home?.asking
  const answerAloud = useCallback(
    approve => send('api/confirm', { id: askedAloud.id, approve }), [askedAloud, send])
  const answerPress = useCallback((approve) => {
    if (!approve || !held.current) return answer(approve)
    return sendExpecting(held.current.ids, held.current.guess, true, 'api/confirm', { id: asking.id })
  }, [answer, asking, sendExpecting])

  const rooms = useMemo(() => home?.rooms.map(room => ({
    ...room, devices: room.devices.map(d => waiting[d.id] ? { ...d, ...waiting[d.id].guess } : d),
  })), [home, waiting])
  useEffect(() => { shownNow.current = rooms?.flatMap(r => r.devices) ?? [] }, [rooms])

  return {
    forNow: rooms ? stillToDo(forNow, rooms) : [],
    rooms, scenes: home?.scenes ?? [], isNight: home?.is_night ?? true, weather: home?.weather ?? null,
    readError, pressError, changes, press, refresh,
    asking: asking ?? askedAloud, answer: askedAloud ? answerAloud : answerPress,
  }
}
