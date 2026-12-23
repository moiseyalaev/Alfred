import { useId, useMemo } from 'react'
import housePlan from '../hooks/housePlan'
import { isActive } from '../hooks/deviceControls'
import RoomScene from './RoomScene'
import styles from './House.module.css'

const FAR = 3000 // the lawn goes on past the edges of the screen
const STARS = [[0.04, 30], [0.16, 74], [0.27, 22], [0.66, 40], [0.93, 84], [-0.12, 60], [-0.3, 110], [1.1, 40], [1.28, 90], [1.45, 30]]

function describe(room) {
  const lit = room.devices.filter(d => d.kind === 'light' && isActive(d)).length
  return `${room.name || 'Other devices'}, ${lit ? `${lit} light${lit > 1 ? 's' : ''} on` : 'lights off'}`
}

/** The home as a house cut open. Rooms glow with their lights, and a tap on one selects it. */
export default function House({ rooms, selected, onSelect, isNarrow, isNight }) {
  const plan = useMemo(() => housePlan(rooms, isNarrow), [rooms, isNarrow])
  const clip = useId()
  const { width, height, ground, house } = plan
  const right = house.x + house.w
  const percent = (value, of) => `${value / of * 100}%`

  return (
    <div className={`${styles.stage} ${isNight ? styles.night : styles.day}`} style={{ '--ratio': width / height }}>
      <div className={styles.fitted} style={{ aspectRatio: `${width} / ${height}` }}>
        <svg viewBox={`0 0 ${width} ${height}`} className={styles.drawing} aria-hidden="true">
          <defs>
            <linearGradient id="house-light" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#ffd98a" stopOpacity=".55" />
              <stop offset="1" stopColor="#ffd98a" stopOpacity=".05" />
            </linearGradient>
          </defs>
          {isNight && STARS.map(([x, y]) => <circle key={x} cx={x * width} cy={y} r="1.8" className={styles.star} />)}
          <circle cx={width - 46} cy="42" r="22" className={styles.sun} />
          {isNight && <circle cx={width - 55} cy="36" r="19" className={styles.moonShadow} />}
          <path
            d={`M${-FAR} ${ground - 60}Q${-300} ${ground - 170} ${width * 0.2} ${ground - 90}T${width + 200} ${ground - 110}T${width + FAR} ${ground - 60}V${ground}H${-FAR}Z`}
            className={styles.hill}
          />
          <rect x={-FAR} y={ground} width={FAR * 2 + width} height={FAR} className={styles.lawn} />

          <rect x={right - 150} y={20} width="34" height="80" className={styles.wall} />
          <path d={`M${house.x - 24} ${house.y + 6} ${house.x + house.w / 2} 6 ${right + 24} ${house.y + 6}Z`} className={styles.roof} />
          <path d={`M${house.x - 24} ${house.y + 6} ${house.x + house.w / 2} 6v13L${house.x + 6} ${house.y + 6}Z`} className={styles.roofLight} />
          <rect x={house.x} y={house.y} width={house.w} height={house.h} className={styles.wall} />

          {plan.rooms.map(({ room, kind, x, y, w, h }, i) => (
            <g key={room.name} transform={`translate(${x} ${y})`}>
              <clipPath id={`${clip}-${i}`}><rect x="-4" width={w + 4} height={h} /></clipPath>
              {!['garage', 'outside', 'attic'].includes(kind) && <rect width={w} height={h} className={styles.room} />}
              <g clipPath={`url(#${clip}-${i})`}><RoomScene kind={kind} w={w} h={h} room={room} /></g>
            </g>
          ))}
          <path d={`M${-FAR} ${ground}H${width + FAR}`} className={styles.horizon} />
        </svg>

        {plan.rooms.map(({ room, x, y, w, h }) => (
          <button
            key={room.name}
            type="button"
            className={`${styles.hit} ${room.name === selected ? styles.selected : ''}`}
            style={{ left: percent(x, width), top: percent(y, height), width: percent(w, width), height: percent(h, height) }}
            aria-label={describe(room)}
            aria-pressed={room.name === selected}
            onClick={() => onSelect(room.name)}
          >
            <span>{room.name || 'Other devices'}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
