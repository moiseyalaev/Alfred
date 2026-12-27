import { useEffect, useMemo, useRef, useState } from 'react'
import { Check, Maximize2, MoveHorizontal, Pencil, RotateCcw, RotateCw, Undo2 } from 'lucide-react'
import { areaOf, cameraOf, viewOf } from '../hooks/mapCamera'
import { isSameName, namePlace, roomAt, sidesOf, withoutOverlaps } from '../hooks/mapGeometry'
import { isActive, isEntry, isOffline, isSwitch, nameIn, powerService, stateText } from '../hooks/deviceControls'
import useGlide from '../hooks/useGlide'
import useSize from '../hooks/useSize'
import MapIcon from './MapIcon'
import MapScene from './MapScene'
import { WeatherLabel } from './Weather'
import house from './House.module.css'
import styles from './HomeMap.module.css'

const PIN = 0.5 // meters above the floor
const HINT_KEY = 'home_map_known' // whether someone has looked into a room here before
const CLOSEST = 170 // pixels for a meter
const FLATTEST = 0.45, STEEPEST = 1.5 // how far someone can tilt the map, in radians

const isOn = (device) => !['binary_sensor', 'sensor'].includes(device.kind) && isActive(device)
/** Whether it needs a look from across the room: open to the outside. */
const isUrgent = (device) => isEntry(device) && isActive(device)
const clamp = (value, low, high) => Math.max(low, Math.min(high, value))

function Pin({ device, x, y, base, isPicked, isDragged, ...events }) {
  const r = isPicked ? 17 : 15
  return (
    <g className={`${styles.pin} ${isOn(device) ? styles.on : ''} ${isUrgent(device) ? styles.urgent : ''} ${isOffline(device) ? styles.off : ''} ${isPicked ? styles.picked : ''} ${isDragged ? styles.dragged : ''}`} role="button" tabIndex={0} aria-label={device.name} {...events}>
      <circle cx={x} cy={y} r="22" fill="transparent" />
      <path d={`M${x} ${y}L${base.join(' ')}`} className={styles.stem} />
      <ellipse cx={base[0]} cy={base[1]} rx="3.5" ry="2.6" className={styles.foot} />
      <circle cx={x} cy={y} r={r} className={styles.head} />
      <MapIcon device={device} x={x - 9} y={y - 9} width={18} height={18} className={styles.icon} />
    </g>
  )
}

/** What a tap on a device shows: its name, what it is doing, and a switch if it has one. */
function Bubble({ device, room, x, y, width, onPress }) {
  const canSwitch = device.may_use && !isOffline(device) && isSwitch(device)
  return (
    <div className={styles.bubble} style={{ left: clamp(x, 96, width - 96), top: y - 24 }}>
      <span><b>{nameIn(room ?? '', device.name)}</b><small>{stateText(device)}</small></span>
      {canSwitch && <button type="button" onClick={() => onPress([device.id], powerService(device))}>{device.state === 'off' ? 'Turn on' : 'Turn off'}</button>}
    </div>
  )
}

function Drawing({ size, home, rooms, selected, onSelect, onPress, isNarrow, isNight }) {
  const { map, floor, spots, devices, note, isEditing, picked } = home
  const isResizing = isEditing && home.tool === 'rooms'
  const adding = isEditing && picked && !spots[picked] ? devices.find(d => d.id === picked) : null
  const here = map.rooms.filter(r => r.floor === floor)
  // On a phone, a long home fits better standing up
  const [turn, setTurn] = useState(() => { const { w, h } = areaOf(here); return isNarrow && w > h ? 1 : 0 })
  const [opened, setOpened] = useState(null) // the room someone looked into
  const [moved, setMoved] = useState(null) // { key, view }: where someone dragged or zoomed the map to
  const [dragged, setDragged] = useState(null)
  const [held, setHeld] = useState(null) // the map as it was when a wall was taken, so that the view keeps still
  const [knows, setKnows] = useState(() => localStorage.getItem(HINT_KEY) !== null)
  const drag = useRef(null)
  const fingers = useRef(new Map())
  const svg = useRef(null)
  const isSmall = isNarrow && size.height < 330 && !isEditing

  // What to look at, as the map writes it: the rooms of an open note, the room of a device to place, or the open room
  const inside = (x, y) => roomAt(map, floor, x, y)
  const roomOf = ({ id }) => inside(spots[id].x, spots[id].y)?.name
  const onMap = name => here.find(r => name && isSameName(r.name, name))?.name
  const looksAt = note ? [...new Set(note.ids.filter(id => spots[id]?.floor === floor).map(id => roomOf({ id })).filter(Boolean))]
    : [onMap(adding?.room) ?? onMap(isResizing ? home.roomToResize ?? opened : opened) ?? (isNarrow ? onMap(selected) : null)].filter(Boolean)
  const chosen = note ? null : looksAt[0]
  const framed = (held ?? map).rooms.filter(r => r.floor === floor)
  const edges = isNarrow ? { left: 14, right: 14, top: 60, bottom: isSmall ? 14 : 62 } : { left: 56, right: 56, top: 74, bottom: 76 }
  const angle = turn * Math.PI / 2 - (isNarrow ? 0.16 : 0.26) // a little from the side, which shows depth
  const whole = viewOf(areaOf(framed), angle, size, { ...edges, most: 90 })
  const about = framed.filter(r => looksAt.includes(r.name))
  const wanted = about.length === 0 ? whole : viewOf(areaOf(about), angle, size, {
    ...Object.fromEntries(Object.entries(edges).map(([side, space]) => [side, space + (isNarrow ? 14 : 50)])), most: isNarrow ? 95 : 125,
  })
  const key = [turn, floor, isEditing, note?.id, ...looksAt].join('|')
  const shown = useGlide(moved?.key === key ? moved.view : wanted, moved?.key === key ? moved.glide ?? key : key)
  const camera = useMemo(() => cameraOf(shown, size), [shown, size])
  const { project } = camera
  const move = (view, glide) => {
    const area = areaOf(framed)
    setMoved({ key, glide, view: { ...view, x: clamp(view.x, area.x, area.x + area.w), y: clamp(view.y, area.y, area.y + area.h), scale: clamp(view.scale, whole.scale * 0.8, CLOSEST) } })
  }

  const pins = devices.filter(d => spots[d.id]?.floor === floor)
  const known = name => rooms.find(r => r.name && isSameName(r.name, name)) // what Home Assistant has for this room
  const lamps = pins.filter(d => d.kind === 'light' && isActive(d)).map(d => ({ id: d.id, room: roomOf(d), device: d, ...spots[d.id] }))
  // A room is lit, too, if only Home Assistant knows where its lamp is. The open room's lamps come first
  const spread = here.filter(r => !r.is_part && !lamps.some(l => l.room === r.name)).flatMap((r) => {
    const device = known(r.name)?.devices.find(d => d.kind === 'light' && isActive(d))
    return device ? [{ x: r.x + r.w / 2, y: r.y + r.h / 2, room: r.name, device, isSpread: true }] : []
  })
  const lit = [...lamps, ...spread].sort((a, b) => (b.room === chosen) - (a.room === chosen))
  const look = (name) => {
    localStorage.setItem(HINT_KEY, 'yes')
    setKnows(true)
    home.setPicked(null)
    setMoved(null)
    if (isResizing) home.setRoomToResize(name)
    const own = known(name)?.name
    const isOpen = !isEditing && name === chosen
    setOpened(isOpen ? null : name)
    if (own && (isNarrow || !isOpen)) onSelect(own) // on a phone, a second tap closes its panel, too
    else if (isNarrow && selected && !isOpen) onSelect(selected)
  }
  const showAll = () => {
    if (note) home.openNote(note.id)
    if (isNarrow && selected && !isEditing) onSelect(selected)
    if (isEditing && looksAt.length) return move(whole, 'whole')
    setOpened(null)
    setMoved(null)
  }

  const at = (e) => {
    const box = svg.current.getBoundingClientRect()
    return [e.clientX - box.left, e.clientY - box.top]
  }
  const pointAt = (clientX, clientY) => {
    const [px, py] = at({ clientX, clientY })
    if (px < 0 || px > size.width || py < 0 || py > size.height) return null
    const [x, y] = camera.floorAt(px, py)
    return inside(x, y) ? { floor, x, y } : null
  }
  const { listen } = home
  useEffect(() => listen(pointAt)) // the list of devices asks which spot is under the pointer
  useEffect(() => {
    const element = svg.current
    const onWheel = (e) => { // React's own can't keep the page from scrolling
      e.preventDefault()
      const point = at(e), pace = e.deltaMode === 1 ? 0.05 : e.ctrlKey ? 0.01 : 0.0018
      move(camera.holding(camera.floorAt(...point), point, { scale: clamp(camera.scale * Math.exp(-e.deltaY * pace), whole.scale * 0.8, CLOSEST) }))
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  })
  const place = (id, x, y) => { if (inside(x, y)) home.place(id, { floor, x, y }) }

  const pinch = () => {
    const [a, b] = [...fingers.current.values()]
    return { middle: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], apart: Math.hypot(a[0] - b[0], a[1] - b[1]), way: Math.atan2(b[1] - a[1], b[0] - a[0]) }
  }
  const take = (e, what) => {
    const isTurn = e.button === 2
    if (e.button && !isTurn) return
    e.stopPropagation()
    svg.current.setPointerCapture(e.pointerId)
    fingers.current.set(e.pointerId, at(e))
    if (fingers.current.size === 2) {
      const { middle, apart, way } = pinch()
      drag.current = { way, angle: shown.angle, floor: camera.floorAt(...middle), apart, scale: camera.scale, isMoved: true, isPinch: true }
    } else if (fingers.current.size === 1) {
      drag.current = { ...what, isTurn, view: shown, from: at(e), floor: camera.floorAt(...at(e)), isMoved: false }
    }
  }
  const onDown = (e, id) => {
    const taken = adding ? undefined : id // while a device is being added, a tap anywhere puts it there
    take(e, { id: taken, spot: spots[taken] })
    if (taken && isEditing) home.setPicked(taken)
  }
  const onWallKey = (e, wall) => {
    const by = { ArrowLeft: -0.1, ArrowUp: -0.1, ArrowRight: 0.1, ArrowDown: 0.1 }[e.key]
    if (!by) return
    e.preventDefault()
    home.remember()
    home.push(map, wall, by)
  }
  const onMove = (e) => {
    const d = drag.current
    if (!d || !fingers.current.has(e.pointerId)) return
    const point = at(e)
    fingers.current.set(e.pointerId, point)
    if (d.isPinch) {
      if (fingers.current.size < 2) return
      const { middle, apart, way } = pinch()
      return move(camera.holding(d.floor, middle, { scale: clamp(d.scale * apart / d.apart, whole.scale * 0.8, CLOSEST), angle: d.angle + way - d.way }))
    }
    const dx = point[0] - d.from[0], dy = point[1] - d.from[1]
    if (!d.isMoved) {
      if (Math.hypot(dx, dy) < 6) return
      d.isMoved = true
      if (!d.isTurn && (d.wall || (d.id && isEditing))) home.remember()
      if (!d.isTurn && d.wall) setHeld(d.start)
    }
    if (d.isTurn) return move({ ...d.view, angle: d.view.angle - dx * 0.006, tilt: clamp(d.view.tilt + dy * 0.004, FLATTEST, STEEPEST) })
    if (!d.wall && !(d.id && isEditing)) return move(camera.holding(d.floor, point))
    const [x, y] = camera.floorAt(...point), mx = x - d.floor[0], my = y - d.floor[1]
    if (d.wall) return home.push(d.start, d.wall, d.wall.along === 'x' ? my : mx)
    setDragged(d.id)
    place(d.id, d.spot.x + mx, d.spot.y + my)
  }
  const onUp = (e) => {
    const d = drag.current
    fingers.current.delete(e.pointerId)
    if (fingers.current.size) return // after a pinch, the other finger does nothing more
    drag.current = null
    setDragged(null)
    setHeld(null)
    if (!d || d.isMoved || d.isTurn || d.wall || e.type === 'pointercancel') return
    if (d.id) {
      if (isEditing) return
      home.setPicked(d.id === picked ? null : d.id)
      const own = known(roomOf({ id: d.id }))?.name
      if (own) onSelect(own, true)
      return
    }
    const point = pointAt(e.clientX, e.clientY)
    if (adding && point) {
      home.remember()
      home.place(picked, point)
    } else if (picked && !adding) home.setPicked(null)
    else if (point) look(inside(point.x, point.y).name)
    else if (looksAt.length) showAll()
  }
  const onKey = (e, id) => {
    const step = { ArrowLeft: [-12, 0], ArrowRight: [12, 0], ArrowUp: [0, -12], ArrowDown: [0, 12] }[e.key]
    if (step && isEditing) {
      e.preventDefault()
      home.remember()
      const [x, y] = project(spots[id].x, spots[id].y)
      place(id, ...camera.floorAt(x + step[0], y + step[1]))
    } else if (e.key === 'Enter') home.setPicked(id)
  }

  // From afar the map stays quiet: an icon only for a door that is open, what a note is about, or what someone
  // tapped. The open room has room for all of its devices. What doesn't respond has an orange dot everywhere.
  const pinned = pins.map(d => ({ d, at: project(spots[d.id].x, spots[d.id].y, PIN), base: project(spots[d.id].x, spots[d.id].y) })).sort((a, b) => a.base[1] - b.base[1])
  const isInside = ({ d }) => chosen && roomOf(d) === chosen
  const icons = isResizing ? [] : pinned.filter(p => note ? note.ids.includes(p.d.id) : p.d.id === picked || isUrgent(p.d) || isInside(p))
  const dots = isResizing || note ? [] : pinned.filter(p => !icons.includes(p) && (isEditing || p.d.state === 'unavailable'))
  const main = here.find(r => r.name === chosen && !r.is_part)
  const sides = isResizing && main ? sidesOf(main) : []
  const named = icons.find(p => p.d.id === picked)
  const taken = [...icons.flatMap(p => [p.at, p.base]), ...dots.map(p => p.base)]
  const letter = isNarrow ? 6.4 : 7
  // Where two names would overlap, the larger room keeps its own. The other can still be tapped
  const names = withoutOverlaps(
    here.filter(r => !r.is_part && r.w * camera.scale > 30).sort((a, b) => (b === main) - (a === main) || b.w * b.h - a.w * a.h)
      .map(room => ({ room, text: `${room.name}  `, ...namePlace(room, taken, project) })), letter,
  )
  const labels = looksAt.length === 0 ? [] : withoutOverlaps(
    [...names.map(n => ({ ...n, isName: true })), ...icons.filter(p => p !== named).map(p => ({ id: p.d.id, text: nameIn(roomOf(p.d) ?? '', p.d.name), x: p.base[0], y: p.base[1] + 13 }))], letter,
  ).filter(l => !l.isName)
  const north = compass(map.north, project)
  const isWhole = looksAt.length === 0 && moved?.key !== key

  return (
    <>
      <MapScene size={size} map={map} floor={floor} camera={camera} lamps={lit} isNight={isNight} />
      <svg
        ref={svg} width={size.width} height={size.height} className={`${styles.map} ${adding ? styles.placing : ''}`} onContextMenu={e => e.preventDefault()}
        onPointerDown={e => onDown(e)} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}
      >
        {isEditing && here.filter(r => r.name === chosen).map((r, i) => (
          <path key={i} className={styles.selected} d={`M${[[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]].map(p => project(...p).join(' ')).join('L')}Z`} />
        ))}
        {sides.map((side, i) => {
          const middle = (side.from + side.to) / 2
          const spot = off => side.along === 'x' ? project(middle, side.at + off, 0.4) : project(side.at + off, middle, 0.4)
          const [x, y] = spot(0), [x2, y2] = spot(1)
          return (
            <g key={i} className={styles.handle} role="button" tabIndex={0} aria-label={`Move the ${['left', 'right', 'upper', 'lower'][i]} wall of ${chosen}`} transform={`translate(${x} ${y})`} onPointerDown={e => take(e, { wall: side, start: map })} onKeyDown={e => onWallKey(e, side)}>
              <circle r="22" fill="transparent" /><circle r="14" />
              <g transform={`rotate(${Math.atan2(y2 - y, x2 - x) * 180 / Math.PI})`}><MoveHorizontal x={-9} y={-9} width={18} height={18} aria-hidden="true" /></g>
            </g>
          )
        })}
        {dots.map(({ d, base }) => (
          <g key={d.id} className={`${styles.spot} ${isOn(d) ? styles.spotOn : ''} ${d.state === 'unavailable' ? styles.spotOff : ''}`} role="button" tabIndex={0} aria-label={d.name} onPointerDown={e => onDown(e, d.id)} onKeyDown={e => onKey(e, d.id)}>
            <circle cx={base[0]} cy={base[1]} r="13" fill="transparent" />
            <circle cx={base[0]} cy={base[1]} r="4.5" className={styles.dotOnMap} />
          </g>
        ))}
        {icons.map(({ d, at: head, base }) => (
          <Pin
            key={d.id} device={d} x={head[0]} y={head[1]} base={base} isPicked={d.id === picked}
            isDragged={d.id === dragged} onPointerDown={e => onDown(e, d.id)} onKeyDown={e => onKey(e, d.id)}
          />
        ))}
        <g transform={`translate(${isNarrow ? size.width - 30 : 38} 84)`} className={styles.compass} aria-hidden="true">
          <circle r="17" />
          <path d={`M${north[0] * -4 - north[1] * 4} ${north[1] * -4 + north[0] * 4}L${north[0] * 5} ${north[1] * 5}L${north[0] * -4 + north[1] * 4} ${north[1] * -4 - north[0] * 4}Z`} />
          <text x={north[0] * 11} y={north[1] * 11 + 3.5}>N</text>
        </g>
      </svg>

      {!dragged && names.map(({ room, x, y }) => (
        <button key={room.name} type="button" className={`${styles.name} ${room.name === chosen ? styles.nameOn : ''} ${looksAt.length && !looksAt.includes(room.name) ? styles.nameAway : ''}`} style={{ left: x, top: y }} disabled={Boolean(adding)} onClick={() => look(room.name)}>
          {room.name}
        </button>
      ))}
      {!dragged && labels.map(l => <span key={l.id} className={styles.label} style={{ left: l.x, top: l.y }}>{l.text}</span>)}
      {named && !dragged && <Bubble device={named.d} room={roomOf(named.d)} x={named.at[0]} y={named.at[1]} width={size.width} onPress={onPress} />}
      {!knows && isWhole && !isEditing && !isSmall && <p className={styles.hint}>Tap a room to look inside</p>}

      {(!isSmall || moved) && <div className={styles.tools}>
        {!isWhole && <div className={styles.group}><button type="button" onClick={showAll}><Maximize2 size={15} aria-hidden="true" /> Whole home</button></div>}
        {!isSmall && <>
          {map.floors.length > 1 && <div className={styles.group} role="group" aria-label="Floor">
            {[...map.floors.keys()].reverse().map(i => (
              <button key={i} type="button" aria-pressed={floor === i} onClick={() => { home.setFloor(i); setOpened(null) }}>{map.floors[i]}</button>
            ))}
          </div>}
          {isWhole && <div className={styles.group}>
            <button type="button" aria-label="Turn left" onClick={() => setTurn(t => t + 1)}><RotateCcw size={17} aria-hidden="true" /></button>
            <button type="button" aria-label="Turn right" onClick={() => setTurn(t => t - 1)}><RotateCw size={17} aria-hidden="true" /></button>
          </div>}
          {isEditing && <div className={styles.group}><button type="button" disabled={!home.undo} onClick={home.undo} aria-label="Undo"><Undo2 size={17} aria-hidden="true" /></button></div>}
          <div className={`${styles.group} ${styles.edit}`}>
            <button type="button" aria-pressed={isEditing} onClick={() => home.edit(!isEditing)}>
              {isEditing ? <><Check size={16} aria-hidden="true" /> Done</> : <><Pencil size={15} aria-hidden="true" /> Edit</>}
            </button>
          </div>
        </>}
      </div>}
    </>
  )
}

/** Where north is on the screen, as [x, y] of length 1. */
function compass(top, project) {
  const angle = -top * Math.PI / 180 // the map's top faces `top`, so north is that much to the left of it
  const [x0, y0] = project(0, 0), [x, y] = project(Math.sin(angle), -Math.cos(angle))
  const length = Math.hypot(x - x0, y - y0)
  return [(x - x0) / length, (y - y0) / length]
}

/** The home as a map in 3D: its real rooms, and every device where it is. */
export default function HomeMap({ isNight, weather, ...rest }) {
  const [ref, size] = useSize()
  return (
    <div ref={ref} className={`${house.stage} ${isNight ? house.night : house.day}`}>
      {size?.width > 0 && size.height > 0 && rest.home.map && <Drawing size={size} isNight={isNight} {...rest} />}
      <WeatherLabel weather={weather} isShort={rest.isNarrow} />
    </div>
  )
}
