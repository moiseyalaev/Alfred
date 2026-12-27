import { useEffect, useMemo, useRef, useState } from 'react'
import { Check, MoveHorizontal, Pencil, RotateCcw, RotateCw, Undo2 } from 'lucide-react'
import { cameraFor, facesOf, inOrder, isSameName, namePlace, roomAt, sidesOf, wallBoxes, wallsOf, withoutOverlaps } from '../hooks/mapGeometry'
import { isActive, isEntry } from '../hooks/deviceControls'
import { wallColor } from '../hooks/lightColors'
import useSize from '../hooks/useSize'
import MapIcon from './MapIcon'
import { WeatherLabel } from './Weather'
import house from './House.module.css'
import styles from './HomeMap.module.css'

const PIN = 0.75 // meters above the floor
const TURN = Math.PI / 2
const START = -0.42 // a little from the side, so that the walls show
const FLOORS = { tile: '#343c42', wood: '#3d3530', carpet: '#33302f' }
const OUTSIDE = '#1b2027'
const WALL = '#59617a', WALL_TOP = '#79819a', GLASS = '#6f98ab', DOOR = '#4c6e7b'

const mixed = (hex, other, share) => {
  const parts = [1, 3, 5].map(i => Math.round(parseInt(hex.slice(i, i + 2), 16) * (1 - share) + parseInt(other.slice(i, i + 2), 16) * share))
  return `#${parts.map(p => p.toString(16).padStart(2, '0')).join('')}`
}
const darker = (hex, share) => mixed(hex, '#0c0f16', share)
const colorOf = (box, isLit) => box.color ? darker(box.color, isLit ? 0.12 : 0.42) : { wall: WALL, glass: GLASS }[box.kind] ?? DOOR
const isOn = (device) => !['binary_sensor', 'sensor'].includes(device.kind) && isActive(device)
/** Whether it needs a look from across the room: open to the outside. */
const isUrgent = (device) => isEntry(device) && isActive(device)

function Pin({ device, x, y, base, isPicked, isNarrow, isDragged, ...events }) {
  const r = (isNarrow ? 11 : 14) + (isPicked ? 2 : 0)
  return (
    <g className={`${styles.pin} ${isOn(device) ? styles.on : ''} ${isUrgent(device) ? styles.urgent : ''} ${isPicked ? styles.picked : ''} ${isDragged ? styles.dragged : ''}`} role="button" tabIndex={0} aria-label={device.name} {...events}>
      <circle cx={x} cy={y} r={isNarrow ? 19 : 22} fill="transparent" />
      <path d={`M${x} ${y}L${base.join(' ')}`} className={styles.stem} />
      <ellipse cx={base[0]} cy={base[1]} rx="3" ry="2.2" className={styles.foot} />
      <circle cx={x} cy={y} r={r} className={styles.head} />
      <MapIcon device={device} x={x - r * 0.58} y={y - r * 0.58} width={r * 1.16} height={r * 1.16} className={styles.icon} />
    </g>
  )
}

function Drawing({ size, home, rooms, selected, onSelect, isNarrow }) {
  const { map, floor, spots, devices, note, isEditing, picked } = home
  const isResizing = isEditing && home.tool === 'rooms'
  const adding = isEditing && picked && !spots[picked] ? devices.find(d => d.id === picked) : null
  // On a phone, a long home fits better standing up
  const [turn, setTurn] = useState(() => START + (isNarrow && isWide(map, floor) ? TURN : 0))
  const [dragged, setDragged] = useState(null)
  const [held, setHeld] = useState(null) // the map as it was when a wall was taken, so that the view keeps still
  const drag = useRef(null)
  const svg = useRef(null)
  const isSmall = isNarrow && size.height < 330 && !isEditing
  const framed = held ?? map
  const { roomToResize } = home
  // The room to look at, as the map writes it. Only while resizing can it be one that Home Assistant doesn't know
  const wanted = isResizing ? roomToResize ?? selected : isEditing ? devices.find(d => d.id === picked)?.room || selected : selected
  const zoomOn = useMemo(() => {
    if (!isNarrow || (!isEditing && !isSmall)) return null // a phone's panel leaves little space
    const about = framed.rooms.filter(r => r.floor === floor && (note
      ? note.ids.some(id => spots[id]?.floor === floor && roomAt(framed, floor, spots[id].x, spots[id].y)?.name === r.name)
      : wanted && isSameName(r.name, wanted)))
    if (!about.length) return null
    const x = Math.min(...about.map(r => r.x)), y = Math.min(...about.map(r => r.y))
    return { x, y, w: Math.max(...about.map(r => r.x + r.w)) - x, h: Math.max(...about.map(r => r.y + r.h)) - y }
  }, [isNarrow, isEditing, isSmall, note, spots, floor, framed, wanted])

  const camera = useMemo(() => cameraFor(framed, floor, turn, size, { zoomOn, isNarrow, hasTools: !isSmall }), [framed, floor, turn, size, zoomOn, isNarrow, isSmall])
  const walls = useMemo(() => wallsOf(map, floor), [map, floor])
  const boxes = useMemo(() => inOrder([
    ...wallBoxes(map, floor, walls, camera.toViewer),
    ...map.furniture.filter(f => f.floor === floor).map(f => ({ x0: f.x, x1: f.x + f.w, y0: f.y, y1: f.y + f.h, z0: f.bottom, z1: f.bottom + f.height, color: f.color })),
  ], camera), [map, floor, walls, camera])

  const { project } = camera
  const here = map.rooms.filter(r => r.floor === floor)
  const inside = (x, y) => roomAt(map, floor, x, y)
  const roomOf = ({ id }) => inside(spots[id].x, spots[id].y)?.name
  const pins = devices.filter(d => spots[d.id]?.floor === floor)
  const lamps = groupBy(pins.filter(d => d.kind === 'light' && isActive(d)), roomOf)
  const isLit = box => lamps.has(inside((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)?.name)
  // What Home Assistant calls this room, if it has it
  const known = name => rooms.find(r => r.name && isSameName(r.name, name))?.name
  const chosen = here.find(r => wanted && isSameName(r.name, wanted))
  const choose = (name) => {
    if (isResizing) home.setRoomToResize(name)
    if (known(name)) onSelect(known(name))
  }

  const pointAt = (clientX, clientY) => {
    const box = svg.current.getBoundingClientRect()
    if (clientX < box.left || clientX > box.right || clientY < box.top || clientY > box.bottom) return null
    const origin = project(0, 0)
    const [x, y] = camera.unproject(clientX - box.left - origin[0], clientY - box.top - origin[1])
    return inside(x, y) ? { floor, x, y } : null
  }
  const { listen } = home
  useEffect(() => listen(pointAt)) // the list of devices asks which spot is under the pointer
  const move = (id, x, y) => { if (inside(x, y)) home.place(id, { floor, x, y }) }

  const onWall = (e, wall) => {
    if (e.button) return
    e.stopPropagation()
    svg.current.setPointerCapture(e.pointerId)
    drag.current = { wall, start: map, x: e.clientX, y: e.clientY, isMoved: false }
  }
  const onWallKey = (e, wall) => {
    const by = { ArrowLeft: -0.1, ArrowUp: -0.1, ArrowRight: 0.1, ArrowDown: 0.1 }[e.key]
    if (!by) return
    e.preventDefault()
    home.remember()
    home.push(map, wall, by)
  }
  const onDown = (e, on) => {
    const id = adding ? undefined : on // while a device is being added, a tap anywhere puts it there
    if (e.button) return
    if (on) e.stopPropagation()
    svg.current.setPointerCapture(e.pointerId)
    drag.current = { id, x: e.clientX, y: e.clientY, turn, spot: spots[id], isMoved: false }
    if (id) home.setPicked(id)
  }
  const onMove = (e) => {
    const d = drag.current
    if (!d) return
    const dx = e.clientX - d.x, dy = e.clientY - d.y
    if (!d.isMoved) {
      if (Math.hypot(dx, dy) < 6) return
      d.isMoved = true
      if (d.wall || (d.id && isEditing)) home.remember()
      if (d.wall) setHeld(d.start)
    }
    if (!d.wall && !(d.id && isEditing)) return setTurn(d.turn - dx / size.width * Math.PI * 1.1)
    const [mx, my] = camera.unproject(dx, dy)
    if (d.wall) return home.push(d.start, d.wall, d.wall.along === 'x' ? my : mx)
    setDragged(d.id)
    move(d.id, d.spot.x + mx, d.spot.y + my)
  }
  const onUp = (e) => {
    const d = drag.current
    drag.current = null
    setDragged(null)
    setHeld(null)
    if (!d || d.isMoved || d.wall || e.type === 'pointercancel') return
    if (d.id) {
      const own = known(roomOf({ id: d.id }))
      if (!isEditing && own) onSelect(own, true)
      return
    }
    const point = pointAt(e.clientX, e.clientY)
    if (!point) return
    if (adding) {
      home.remember()
      home.place(picked, point)
    } else {
      home.setPicked(null)
      choose(inside(point.x, point.y).name)
    }
  }
  const onKey = (e, id) => {
    const step = { ArrowLeft: [-12, 0], ArrowRight: [12, 0], ArrowUp: [0, -12], ArrowDown: [0, 12] }[e.key]
    if (step && isEditing) {
      e.preventDefault()
      home.remember()
      const [mx, my] = camera.unproject(...step)
      move(id, spots[id].x + mx, spots[id].y + my)
    } else if (e.key === 'Enter') home.setPicked(id)
  }

  // The panel lists the devices, so the map stays quiet: an icon only for a door that is open, what a note
  // is about, or what someone tapped. The chosen room has small dots, which become icons for moving them.
  // What doesn't respond has an orange dot, in every room.
  const pinned = pins.map(d => ({ d, at: project(spots[d.id].x, spots[d.id].y, PIN), base: project(spots[d.id].x, spots[d.id].y) })).sort((a, b) => a.base[1] - b.base[1])
  const isInside = ({ d }) => chosen && roomOf(d) === chosen.name
  const shown = isResizing ? [] : pinned.filter(p => note ? note.ids.includes(p.d.id)
    : p.d.id === picked || isUrgent(p.d) || (isEditing && isInside(p)))
  const dots = isResizing || note ? [] : pinned.filter(p => !shown.includes(p) && (isEditing || isInside(p) || p.d.state === 'unavailable'))
  const sides = isResizing && chosen ? sidesOf(here.find(r => r.name === chosen.name && !r.is_part) ?? chosen) : []
  const named = shown.find(p => p.d.id === picked)
  // Where two names would overlap, the larger room keeps its own. The other can still be tapped
  const names = withoutOverlaps(
    here.filter(r => !r.is_part).sort((a, b) => (b === chosen) - (a === chosen) || b.w * b.h - a.w * a.h)
      .map(room => ({ room, text: room.name, ...namePlace(room, [...shown.map(p => p.at), ...dots.map(p => p.base)], project) })),
    isNarrow ? 6 : 6.8,
  )
  const north = compass(map.north, project)

  return (
    <>
      <svg
        ref={svg} width={size.width} height={size.height} className={styles.map}
        onPointerDown={e => onDown(e)} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}
      >
        <defs>
          <radialGradient id="map-lamp"><stop offset="0" stopColor="#ffd98a" stopOpacity=".62" /><stop offset="1" stopColor="#ffd98a" stopOpacity="0" /></radialGradient>
          {here.map((r, i) => <clipPath key={i} id={`map-room-${i}`}><rect x={r.x} y={r.y} width={r.w} height={r.h} /></clipPath>)}
        </defs>
        <g transform={`matrix(${camera.matrix})`}>
          <g className={styles.shadow}>{here.map((r, i) => <rect key={i} x={r.x - 0.35} y={r.y - 0.35} width={r.w + 0.7} height={r.h + 0.7} rx=".2" />)}</g>
          {here.map((r, i) => {
            const lit = lamps.get(r.name) ?? []
            const base = r.is_outside ? OUTSIDE : FLOORS[r.surface]
            return (
              <g key={i} clipPath={`url(#map-room-${i})`}>
                <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={lit.length ? mixed(base, wallColor(lit[0]), 0.3) : base} />
                {lit.map(d => <circle key={d.id} cx={spots[d.id].x} cy={spots[d.id].y} r="2.6" fill="url(#map-lamp)" />)}
                {!note && r.name === chosen?.name && <rect x={r.x} y={r.y} width={r.w} height={r.h} className={`${styles.selected} ${adding ? styles.here : ''}`} />}
              </g>
            )
          })}
        </g>
        {boxes.map((box, i) => {
          const color = colorOf(box, isLit(box)), faces = facesOf(box, camera)
          return [['top', 0], ['sideX', 0.32], ['sideY', 0.5]].map(([side, shade]) => {
            const fill = side === 'top' && box.kind === 'wall' ? WALL_TOP : darker(color, shade)
            return <polygon key={`${i}${side}`} points={faces[side]} fill={fill} stroke={fill} strokeWidth=".6" />
          })
        })}
        {sides.map((side, i) => {
          const middle = (side.from + side.to) / 2
          const spot = off => side.along === 'x' ? project(middle, side.at + off, 0.4) : project(side.at + off, middle, 0.4)
          const [x, y] = spot(0), [x2, y2] = spot(1)
          return (
            <g key={i} className={styles.handle} role="button" tabIndex={0} aria-label={`Move the ${['left', 'right', 'upper', 'lower'][i]} wall of ${chosen.name}`} transform={`translate(${x} ${y})`} onPointerDown={e => onWall(e, side)} onKeyDown={e => onWallKey(e, side)}>
              <circle r="22" fill="transparent" /><circle r="14" />
              <g transform={`rotate(${Math.atan2(y2 - y, x2 - x) * 180 / Math.PI})`}><MoveHorizontal x={-9} y={-9} width={18} height={18} aria-hidden="true" /></g>
            </g>
          )
        })}
        {dots.map(({ d, base }) => (
          <g key={d.id} className={`${styles.spot} ${isOn(d) ? styles.spotOn : ''} ${d.state === 'unavailable' ? styles.spotOff : ''}`} role="button" tabIndex={0} aria-label={d.name} onPointerDown={e => onDown(e, d.id)} onKeyDown={e => onKey(e, d.id)}>
            <circle cx={base[0]} cy={base[1]} r="13" fill="transparent" />
            <circle cx={base[0]} cy={base[1]} r="3.5" className={styles.dotOnMap} />
          </g>
        ))}
        {shown.map(({ d, at, base }) => (
          <Pin
            key={d.id} device={d} x={at[0]} y={at[1]} base={base} isNarrow={isNarrow && !zoomOn} isPicked={d.id === picked}
            isDragged={d.id === dragged} onPointerDown={e => onDown(e, d.id)} onKeyDown={e => onKey(e, d.id)}
          />
        ))}
        <g transform={`translate(${isNarrow ? size.width - 30 : 40} 82)`} className={styles.compass}>
          <path d={`M0 0L${north[0] * 13} ${north[1] * 13}`} />
          <text x={north[0] * 21} y={north[1] * 21 + 4}>N</text>
        </g>
      </svg>

      {!dragged && names.map(({ room, x, y }) => (
        <button key={room.name} type="button" className={`${styles.name} ${room.name === chosen?.name ? styles.nameOn : ''}`} style={{ left: x, top: y }} disabled={Boolean(adding) || (!isResizing && !known(room.name))} onClick={() => { home.setPicked(null); choose(room.name) }}>
          {room.name}
        </button>
      ))}
      {named && <p className={styles.tag} style={{ left: Math.max(60, Math.min(size.width - 60, named.at[0])), top: named.at[1] - (isNarrow ? 17 : 20) }}>{named.d.name}</p>}

      {!isSmall && <div className={styles.tools}>
        {map.floors.length > 1 && <div className={styles.group} role="group" aria-label="Floor">
          {[...map.floors.keys()].reverse().map(i => (
            <button key={i} type="button" aria-pressed={floor === i} onClick={() => home.setFloor(i)}>{map.floors[i]}</button>
          ))}
        </div>}
        <div className={styles.group}>
          <button type="button" aria-label="Turn left" onClick={() => setTurn(t => t + TURN)}><RotateCcw size={17} aria-hidden="true" /></button>
          <button type="button" aria-label="Turn right" onClick={() => setTurn(t => t - TURN)}><RotateCw size={17} aria-hidden="true" /></button>
        </div>
        {isEditing && <div className={styles.group}><button type="button" disabled={!home.undo} onClick={home.undo} aria-label="Undo"><Undo2 size={17} aria-hidden="true" /></button></div>}
        <div className={`${styles.group} ${styles.edit}`}>
          <button type="button" aria-pressed={isEditing} onClick={() => home.edit(!isEditing)}>
            {isEditing ? <><Check size={16} aria-hidden="true" /> Done</> : <><Pencil size={15} aria-hidden="true" /> Edit</>}
          </button>
        </div>
      </div>}
    </>
  )
}

/** `Map.groupBy`, which older phones don't have. */
function groupBy(list, keyOf) {
  const groups = new Map()
  for (const item of list) groups.set(keyOf(item), [...(groups.get(keyOf(item)) ?? []), item])
  return groups
}

function isWide(map, floor) {
  const here = map.rooms.filter(r => r.floor === floor)
  const length = (p, l) => Math.max(...here.map(r => r[p] + r[l])) - Math.min(...here.map(r => r[p]))
  return length('x', 'w') > length('y', 'h')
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
      {size?.width > 0 && size.height > 0 && rest.home.map && <Drawing size={size} {...rest} />}
      <WeatherLabel weather={weather} isShort={rest.isNarrow} />
    </div>
  )
}
