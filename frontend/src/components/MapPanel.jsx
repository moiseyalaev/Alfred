import { useRef, useState } from 'react'
import { ArrowRightLeft, Plus, Search, Sparkle, Trash2 } from 'lucide-react'
import { inFeet, isSameName, sidesOf, toMeters } from '../hooks/mapGeometry'
import { mapFromText } from '../hooks/mapNotes'
import MapIcon from './MapIcon'
import styles from './HomeMap.module.css'

const LISTED = 8 // devices to offer before someone searches
const ASK = 'Read the map of my home. What is wrong, or could work better in this particular home, because of where things are? '
  + 'Look at devices that drop out and what is around them, and at automations that would fit. Give me the two or three most useful ideas.'

/** Devices that are not on the map. A mouse can drag one there; a tap chooses it, and a second tap on the map puts it down. */
function AddDevice({ home, isNarrow }) {
  const [query, setQuery] = useState('')
  const start = useRef(null)
  const wasDragged = useRef(false) // the browser sends a click after a drag as well
  const [ghost, setGhost] = useState(null)
  const [isOpen, setOpen] = useState(!isNarrow) // on a phone the list would cover the map
  const words = query.toLowerCase().split(' ').filter(Boolean)
  const found = home.missing.filter(d => words.every(w => `${d.name} ${d.room} ${d.kind} ${d.device_class ?? ''}`.toLowerCase().includes(w)))

  const onUp = (e, device) => {
    wasDragged.current = Boolean(ghost)
    start.current = null
    setGhost(null)
    const spot = ghost && home.spotAt(e.clientX, e.clientY)
    if (!spot) return
    home.remember()
    home.place(device.id, spot)
    home.setPicked(device.id)
  }
  if (!home.missing.length) return <p className={styles.small}>Every device is on the map.</p>
  if (!isOpen) {
    return (
      <button type="button" className={styles.add} onClick={() => setOpen(true)}>
        <Plus size={17} aria-hidden="true" /> Add a device <small>{home.missing.length} not on the map</small>
      </button>
    )
  }
  return (
    <>
      <label className={styles.search}>
        <Search size={16} aria-hidden="true" />
        <input id="map-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder={`Add one of ${home.missing.length} devices`} aria-label="Search devices to add" />
      </label>
      <ul className={styles.adds}>
        {found.slice(0, LISTED).map(d => (
          <li key={d.id}>
            <button
              type="button"
              onClick={() => { if (!wasDragged.current) home.chooseToPlace(d.id); wasDragged.current = false }}
              onPointerDown={e => { if (e.pointerType === 'mouse' && !e.button) { start.current = [e.clientX, e.clientY]; e.currentTarget.setPointerCapture(e.pointerId) } }}
              onPointerMove={e => { if (start.current && (ghost || Math.hypot(e.clientX - start.current[0], e.clientY - start.current[1]) > 6)) setGhost({ x: e.clientX, y: e.clientY, name: d.name }) }}
              onPointerUp={e => onUp(e, d)}
              onPointerCancel={() => { start.current = null; setGhost(null) }}
            >
              <MapIcon device={d} /><span>{d.name}<small>{d.room}</small></span><Plus size={17} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      {found.length === 0 && <p className={styles.small}>No device with that name is waiting to be added.</p>}
      {found.length > LISTED && <p className={styles.small}>{found.length - LISTED} more. Search to find them.</p>}
      {ghost && <span className={styles.ghost} style={{ left: ghost.x, top: ghost.y }}>{ghost.name}</span>}
    </>
  )
}

function Devices({ home, isNarrow, onPress }) {
  const { picked, spots, devices } = home
  const device = devices.find(d => d.id === picked)
  if (device && !spots[device.id]) {
    return (
      <div className={styles.ask}>
        <p>Tap where <b>{device.name}</b> is. {device.room && `Home Assistant has it in the ${device.room}.`}</p>
        <span><button type="button" onClick={() => home.setPicked(null)}>Cancel</button></span>
      </div>
    )
  }
  const room = device && home.roomOf(device.id)?.name
  const isElsewhere = room && !isSameName(room, device.room)
  // Only where Home Assistant has that room, too
  const canMove = isElsewhere && devices.some(d => isSameName(d.room, room))
  const blink = async () => { // ends as it began
    const services = device.state === 'off' ? ['turn_on', 'turn_off'] : ['turn_off', 'turn_on']
    for (const service of [...services, ...services]) {
      await onPress([device.id], service)
      await new Promise(resolve => setTimeout(resolve, 500))
    }
  }
  return (
    <>
      {device ? (
        <div className={styles.chosen}>
          <b>{device.name}</b>
          {isElsewhere && <p className={styles.small}>In the {room} here. {device.room ? `Home Assistant has it in the ${device.room}.` : 'Home Assistant has it in no room.'}</p>}
          <span>
            {canMove && <button type="button" onClick={() => home.moveRoom(device.id, room)}><ArrowRightLeft size={15} aria-hidden="true" /> Move to {room} in Home Assistant</button>}
            {device.kind === 'light' && <button type="button" onClick={blink}><Sparkle size={15} aria-hidden="true" /> Blink it</button>}
            <button type="button" onClick={() => home.takeOff(device.id)}><Trash2 size={15} aria-hidden="true" /> Take off the map</button>
          </span>
        </div>
      ) : <p className={styles.help}>Tap a room, then drag its devices to where they really are.</p>}
      <AddDevice home={home} isNarrow={isNarrow} />
    </>
  )
}

function Size({ label, meters, onChange }) {
  const [text, setText] = useState(null)
  const isWrong = text !== null && toMeters(text) === null
  const finish = () => {
    if (text !== null && !isWrong) onChange(toMeters(text))
    setText(null)
  }
  return (
    <label className={styles.size}>
      {label}
      <input value={text ?? inFeet(meters)} aria-invalid={isWrong} onFocus={e => e.target.select()} onChange={e => setText(e.target.value)} onBlur={finish} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }} />
      <small>{meters.toFixed(2)} m</small>
    </label>
  )
}

function Rooms({ home, selected }) {
  const wanted = home.roomToResize ?? selected
  const room = home.map.rooms.find(r => r.floor === home.floor && !r.is_part && isSameName(r.name, wanted))
  if (!room) return <p className={styles.help}>Tap a room to change its size.</p>
  const [, right, , lower] = sidesOf(room)
  const push = (wall, by) => { home.remember(); home.push(home.map, wall, by) }
  return (
    <>
      <p className={styles.help}><b>{room.name}</b>: drag a wall, or type what you measured. The rooms next to it adjust.</p>
      <div className={styles.sizes}>
        <Size key={`w${room.name}`} label="Across the map" meters={room.w} onChange={m => push(right, m - room.w)} />
        <Size key={`h${room.name}`} label="Down the map" meters={room.h} onChange={m => push(lower, m - room.h)} />
      </div>
    </>
  )
}

/** Putting in a map that was drawn elsewhere, and keeping a copy of this one. */
function OtherMap({ home }) {
  const [text, setText] = useState('')
  const [said, setSaid] = useState(null)
  const [isSure, setIsSure] = useState(false)
  const run = async (work) => {
    try {
      setSaid(await work())
    } catch (err) {
      setSaid(err.message)
    }
  }
  const use = () => run(async () => {
    const { map, unknown } = mapFromText(text, home.devices)
    await home.replace(map)
    setText('')
    return unknown.length ? `Not found in Home Assistant, so not on the map: ${unknown.join(', ')}.` : null
  })
  const copy = () => run(async () => {
    const now = JSON.stringify(home.map)
    try {
      await navigator.clipboard.writeText(now)
      return 'Copied.'
    } catch { // not over plain http
      setText(now)
      return 'Copy the text above.'
    }
  })
  return (
    <div className={styles.panel}>
      <textarea id="map-text" className={styles.text} value={text} onChange={e => setText(e.target.value)} placeholder="Paste a map here" aria-label="A map to use" />
      <div className={styles.row}>
        <button type="button" className={styles.add} disabled={!text.trim()} onClick={use}>Use this map</button>
        {home.map && <button type="button" className={styles.add} onClick={copy}>Copy my map</button>}
        {home.map && <button type="button" className={styles.add} onClick={() => isSure ? run(() => home.replace(null)) : setIsSure(true)}>{isSure ? 'Yes, remove it for good' : 'Remove the map'}</button>}
      </div>
      {said && <p className={styles.help} role="status">{said}</p>}
    </div>
  )
}

function Editor({ home, ...rest }) {
  return (
    <>
      <div className={`${styles.group} ${styles.tabs}`} role="group" aria-label="What to change">
        {[['devices', 'Devices'], ['rooms', 'Rooms']].map(([id, label]) => (
          <button key={id} type="button" aria-pressed={home.tool === id} onClick={() => home.setTool(id)}>{label}</button>
        ))}
      </div>
      {home.tool === 'rooms' ? <Rooms home={home} {...rest} /> : <Devices home={home} {...rest} />}
      <details className={styles.more}>
        <summary>Another map, or a copy of this one</summary>
        <OtherMap home={home} />
      </details>
    </>
  )
}

function Notes({ home, onAsk }) {
  return (
    <>
      {home.notes.length > 0 && (
        <ul className={styles.findings}>
          {home.notes.map(n => (
            <li key={n.id} className={home.note?.id === n.id ? styles.shown : ''}>
              <button type="button" className={styles.finding} aria-expanded={home.note?.id === n.id} onClick={() => home.openNote(n.id)}>
                <span className={`${styles.dot} ${n.isProblem ? styles.wrong : ''}`} /> {n.title}
              </button>
              {home.note?.id === n.id && <div className={styles.why}><p>{n.why}</p></div>}
            </li>
          ))}
        </ul>
      )}
      {Object.keys(home.spots).length === 0
        ? <p className={styles.help}>No device is on the map yet. Press Edit to put them where they are.</p>
        : <button type="button" className={styles.add} onClick={() => onAsk(ASK)}>Ask Alfred what could work better here</button>}
    </>
  )
}

/** Next to the map: what it shows, or the tools to change it. */
export default function MapPanel({ home, onAsk, ...rest }) {
  return (
    <div className={styles.panel}>
      {home.error && <p className={styles.problem} role="alert">{home.error}</p>}
      {home.map === null && (
        <>
          <p className={styles.help}>There is no map of your home yet. Claude can draw one from your vacuum’s map, a floor plan or a video. How that works is in <a href="https://github.com/moiseyalaev/Alfred/blob/main/docs/home-map.md" target="_blank" rel="noreferrer">the guide</a>.</p>
          <OtherMap home={home} />
        </>
      )}
      {home.map && (home.isEditing ? <Editor home={home} {...rest} /> : <Notes home={home} onAsk={onAsk} />)}
    </div>
  )
}
