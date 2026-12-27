import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import request, { sendJson } from './request'
import { mapNotes } from './mapNotes'
import { pushWall, roomAt } from './mapGeometry'

const PICTURE_KEY = 'home_picture' // 'house' or 'map', for this browser
const EVERY_MS = 30000 // for the sensors, and what someone changed on another screen
const SAVE_MS = 700 // after the last change

/**
 * The map of the home, for admins: whether it is shown, what is on it, and changing it.
 * `map` is undefined until it is read, and null if there is none.
 */
export default function useHomeMap({ isAdmin, isShown, rooms }) {
  const [picture, setPicture] = useState(() => localStorage.getItem(PICTURE_KEY) ?? 'house')
  const isOn = isAdmin && picture === 'map'
  const [map, setMap] = useState()
  const [sensors, setSensors] = useState([])
  const [error, setError] = useState(null)
  const [before, setBefore] = useState([]) // for Undo
  const [floor, setFloor] = useState(0)
  const [isEditing, setIsEditing] = useState(false)
  const [tool, setTool] = useState('devices') // or 'rooms'
  const [picked, setPicked] = useState(null) // a device's id
  const [roomToResize, setRoomToResize] = useState(null)
  const dropAt = useRef(null) // the drawing's way to say which spot is under the pointer
  const [note, setNote] = useState(null) // the id of the note that is open

  const version = useRef(0)
  const unsaved = useRef() // the newest map that isn't saved yet
  const isSaving = useRef(false)
  const timer = useRef()

  const read = useCallback(async () => {
    try {
      const data = await request('api/map')
      setSensors(prev => JSON.stringify(prev) === JSON.stringify(data.sensors) ? prev : data.sensors)
      if (unsaved.current !== undefined || isSaving.current) return // what is on the screen is newer
      setMap(prev => prev !== undefined && version.current === data.version ? prev : data.map)
      if (version.current !== data.version) setBefore([])
      version.current = data.version
      setError(null)
    } catch (err) {
      setError(err.message)
    }
  }, [])

  const save = useCallback(async () => {
    clearTimeout(timer.current)
    if (isSaving.current) return // it goes on with the newest when it is done
    isSaving.current = true
    try {
      while (unsaved.current !== undefined) {
        const next = unsaved.current
        const data = await sendJson('PUT', 'api/map', { map: next, version: version.current })
        version.current = data.version
        if (unsaved.current === next) unsaved.current = undefined
      }
      setError(null)
    } catch (err) {
      setError(`Your last change isn't saved. ${err.message}`)
      if (/changed somewhere else/.test(err.message)) {
        unsaved.current = undefined
        version.current = -1 // so that the next look takes what is there
      }
    }
    isSaving.current = false
    if (version.current === -1) read()
  }, [read])

  useEffect(() => {
    if (!isOn || !isShown) return
    const tick = () => { if (!document.hidden) unsaved.current === undefined ? read() : save() }
    const first = setTimeout(tick)
    const every = setInterval(tick, EVERY_MS)
    return () => {
      clearTimeout(first)
      clearInterval(every)
    }
  }, [isOn, isShown, read, save])

  // Leaving the page within the short wait would lose the last change
  useEffect(() => {
    const onHide = () => { if (document.hidden && unsaved.current !== undefined) save() }
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [save])

  const change = (next) => {
    setMap(next)
    unsaved.current = next
    clearTimeout(timer.current)
    timer.current = setTimeout(save, SAVE_MS)
  }
  const remember = () => setBefore(prev => [...prev.slice(-30), map])

  const listen = useCallback((find) => { dropAt.current = find }, [])

  const devices = useMemo(() => [
    ...(rooms ?? []).flatMap(r => r.devices.map(d => ({ ...d, room: r.name }))), ...sensors,
  ], [rooms, sensors])
  const notes = useMemo(() => map ? mapNotes(map, devices) : [], [map, devices])
  const spots = map?.spots ?? {}

  return {
    isOn, picture, map, spots, devices, notes, error, floor, isEditing, tool, picked, setPicked, roomToResize, setRoomToResize, listen,
    spotAt: (x, y) => dropAt.current?.(x, y),
    note: notes.find(n => n.id === note) ?? null,
    missing: devices.filter(d => !spots[d.id]),
    choosePicture: (next) => {
      setPicture(next)
      localStorage.setItem(PICTURE_KEY, next)
      setIsEditing(false)
    },
    setFloor: (next) => { setFloor(next); setNote(null) },
    openNote: (id) => {
      const next = id === note ? null : id
      setNote(next)
      setPicked(null)
      if (next) setFloor(spots[notes.find(n => n.id === next).ids[0]].floor)
    },
    edit: (on) => { setIsEditing(on); setPicked(null); setNote(null); setTool('devices') },
    setTool: (next) => { setTool(next); setPicked(null); setRoomToResize(null) },
    remember,
    /** Take another map, or none. Throws if Alfred can't use it, and then nothing changes. */
    replace: async (next) => {
      await save()
      const data = next
        ? await sendJson('PUT', 'api/map', { map: next, version: version.current })
        : await request(`api/map?version=${version.current}`, { method: 'DELETE' })
      version.current = data.version
      setMap(next && (await request('api/map')).map) // with what a short map leaves out
      setBefore(map && next ? [...before, map] : [])
      setFloor(0)
      setNote(null)
      setIsEditing(false)
    },
    place: (id, spot) => change({ ...map, spots: { ...map.spots, [id]: spot } }),
    takeOff: (id) => {
      remember()
      change({ ...map, spots: Object.fromEntries(Object.entries(map.spots).filter(([key]) => key !== id)) })
      setPicked(null)
    },
    chooseToPlace: (id) => { // shows the floor of its room
      setPicked(id)
      setNote(null)
      const room = map.rooms.find(r => r.name.toLowerCase() === devices.find(d => d.id === id)?.room.toLowerCase())
      if (room) setFloor(room.floor)
    },
    push: (start, wall, by) => change(pushWall(start, floor, wall, by)),
    roomOf: (id) => spots[id] && roomAt(map, spots[id].floor, spots[id].x, spots[id].y),
    undo: before.length ? () => { change(before.at(-1)); setBefore(before.slice(0, -1)) } : null,
    moveRoom: async (id, room) => {
      try {
        const { problem } = await sendJson('POST', 'api/map/room', { entity_id: id, room })
        setError(problem)
        read()
      } catch (err) {
        setError(err.message)
      }
    },
  }
}
