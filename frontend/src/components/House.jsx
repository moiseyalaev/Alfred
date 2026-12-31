import { useId, useMemo } from 'react'
import { DoorOpen, LockOpen } from 'lucide-react'
import housePlan, { WALL } from '../hooks/housePlan'
import { isActive, isEntry } from '../hooks/deviceControls'
import { gradientId, lightColor } from '../hooks/lightColors'
import useSize from '../hooks/useSize'
import { weatherLook } from '../hooks/weather'
import RoomScene, { Garden } from './RoomScene'
import { Falling, Sky, WeatherLabel } from './Weather'
import styles from './House.module.css'

const LINE = 14 // the height of a line of a room's name
const LOW = 60 // a lower room shows its name and whether it is lit, without the furniture

function describe(room) {
  const lit = room.devices.filter(d => d.kind === 'light' && isActive(d)).length
  return `${room.name || 'Other devices'}, ${lit ? `${lit} light${lit > 1 ? 's' : ''} on` : 'lights off'}`
}

function Drawing({ size, rooms, selected, onSelect, isNarrow, isNight, weather }) {
  const { width, height } = size
  const { ground, front, roof, house, rooms: placed } = useMemo(
    () => housePlan(rooms, { width, height, isNarrow }), [rooms, width, height, isNarrow])
  const clip = useId()
  const right = house.x + house.w
  const eaves = isNarrow ? 8 : 20
  const top = house.y - roof + 4
  // What the name covers: one line in a low room, two where there is space
  const isLow = (h) => h < LOW
  const linesIn = (h) => h > 26 ? 2 : 1
  const topOf = (h) => isLow(h) ? 0 : linesIn(h) * LINE + (h >= 84 ? 6 : 2)
  const colors = [...new Set(rooms.flatMap(r => r.devices).filter(d => d.kind === 'light').map(lightColor)), lightColor()]
  const outside = isNarrow ? [{ x: 0, y: house.y + house.h, w: width }]
    : [{ x: 0, y: 0, w: Math.max(house.x - eaves, 0) }, { x: right + eaves, y: 0, w: width }]

  return (
    <>
      <svg width={width} height={height} className={styles.drawing} aria-hidden="true">
        <defs>
          {[...new Set(colors)].map(color => (
            <linearGradient key={color} id={gradientId(color)} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={color} stopOpacity=".55" />
              <stop offset="1" stopColor={color} stopOpacity=".05" />
            </linearGradient>
          ))}
          <clipPath id={`${clip}-outside`}>{outside.map(o => <rect key={o.x} x={o.x} y={o.y} width={o.w} height={height} />)}</clipPath>
        </defs>
        <Sky width={width} height={height} isNight={isNight} weather={weather} />
        <path
          d={`M0 ${ground - 50}Q${width * 0.15} ${ground - 120} ${width * 0.4} ${ground - 80}T${width} ${ground - 90}V${ground}H0Z`}
          className={styles.hill}
        />
        <Falling width={width} height={height} weather={weather} />
        {!isNarrow && <><Garden x={0} w={house.x} ground={ground} /><Garden x={right} w={width - right} ground={ground} /></>}
        <rect y={isNarrow ? house.y + house.h - 2 : ground} width={width} height={height} className={styles.lawn} />

        {isNarrow && !isLow(front) && <Garden x={0} w={width} ground={ground} size={front / 130} />}

        <rect x={right - house.w * 0.24} y={top + roof * 0.1} width={roof * 0.3} height={roof * 0.8} className={styles.wall} />
        <path d={`M${house.x - eaves} ${house.y + 3} ${house.x + house.w * 0.24} ${top}H${right - house.w * 0.24}L${right + eaves} ${house.y + 3}Z`} className={styles.roof} />
        <path d={`M${house.x - eaves} ${house.y + 3} ${house.x + house.w * 0.24} ${top}h9L${house.x + 8} ${house.y + 3}Z`} className={styles.roofLight} />
        {weatherLook(weather).isSnowy && <path d={`M${house.x + house.w * 0.24 - 6} ${top + 5}q3-8 10-8H${right - house.w * 0.24 - 4}q7 0 10 8q-${house.w * 0.13} 5-${house.w * 0.26} 0t-${house.w * 0.26} 0Z`} className={styles.snow} />}
        <rect x={house.x} y={house.y} width={house.w} height={house.h} className={styles.wall} />

        {placed.map(({ room, kind, variant, x, y, w, h }, i) => (
          <g key={room.name} transform={`translate(${x} ${y})`}>
            <clipPath id={`${clip}-${i}`}><rect width={w} height={h} /></clipPath>
            <g clipPath={`url(#${clip}-${i})`}><RoomScene kind={kind} variant={variant} w={w} h={h} top={topOf(h)} room={room} /></g>
          </g>
        ))}
        {!isNarrow && <path d={`M0 ${ground}H${width}`} className={styles.horizon} />}
        <g clipPath={`url(#${clip}-outside)`}><Falling width={width} height={height} weather={weather} isNear /></g>
      </svg>
      <WeatherLabel weather={weather} isShort={isNarrow && height <= 380} />

      {placed.map(({ room, x, y, w, h }) => {
        const open = room.devices.filter(d => isEntry(d) && isActive(d))
        const Icon = open[0]?.kind === 'lock' ? LockOpen : DoorOpen
        return (
          <button
            key={room.name}
            type="button"
            className={`${styles.hit} ${isLow(h) ? styles.low : ''} ${room.name === selected ? styles.selected : ''}`}
            // Half of the wall belongs to the room too, which makes it easier to hit
            style={{ left: x - WALL / 2, top: y - WALL / 2, width: w + WALL, height: h + WALL, '--lines': linesIn(h) }}
            aria-label={describe(room)}
            aria-pressed={room.name === selected}
            onClick={() => onSelect(room.name)}
          >
            <span className={styles.name}>{room.name || 'Other devices'}</span>
            {open.length > 0 && <Icon size={16} className={styles.open} aria-hidden="true" />}
          </button>
        )
      })}
    </>
  )
}

/** The home as a house cut open. Rooms glow with their lights, and a tap on one selects it. */
export default function House({ isNight, weather, ...rest }) {
  const { isGrey, isSnowy, isWindy } = weatherLook(weather)
  const [ref, size] = useSize()
  return (
    <div ref={ref} className={[styles.stage, isNight ? styles.night : styles.day, isGrey && styles.grey, isSnowy && styles.white, isWindy && styles.windy].filter(Boolean).join(' ')}>
      {size?.width > 0 && size.height > 0 && <Drawing size={size} isNight={isNight} weather={weather} {...rest} />}
    </div>
  )
}
