import { useId } from 'react'
import { weatherLook, weatherText } from '../hooks/weather'
import house from './House.module.css'
import styles from './Weather.module.css'

const STARS = [[0.04, 50], [0.16, 74], [0.27, 12], [0.66, 14], [0.93, 84], [0.1, 110], [0.55, 8], [0.4, 18]]
const TILE = 120 // the pattern of drops or flakes repeats after so many pixels
const DROPS = [[8, 6], [31, 48], [52, 15], [70, 84], [92, 36], [108, 96], [20, 100], [60, 62]]

const Cloud = ({ x, y, size }) => (
  <path transform={`translate(${x} ${y}) scale(${size})`} d="M10 30Q-2 30-2 20T10 11Q14-2 28 0T46 10Q62 8 62 20T50 30Z" />
)

/** The sky behind the house: stars, sun or moon, and clouds. */
export function Sky({ width, height, isNight, weather }) {
  const { isGrey, clouds, isStormy, isWindy } = weatherLook(weather)
  const isWide = width > 640
  const size = isWide ? 1.6 : 0.75
  const x = width - (isWide ? 190 : 150) // beside the switch between House and Map
  const y = isWide ? 54 : 20
  return (
    <>
      {isNight && !isGrey && STARS.map(([left, top]) => <circle key={left} cx={left * width} cy={top} r="1.2" className={house.star} />)}
      {!isGrey && <circle cx={x} cy={y} r={isWide ? 22 : 13} className={house.sun} />}
      {!isGrey && isNight && <circle cx={x - 6} cy={y - 4} r={isWide ? 19 : 11} className={house.moonShadow} />}
      <g className={`${styles.clouds} ${isNight ? styles.dark : ''} ${isWindy ? styles.fast : ''}`}>
        {[[0.84, 12], [0.6, 4], [0.36, 6], [0.9, 60]].slice(0, clouds).map(([left, top]) => (
          <Cloud key={left} x={left * width - 30 * size} y={isWide ? top * 2.4 : Math.min(top, height * 0.2)} size={size} />
        ))}
      </g>
      {isStormy && (
        <>
          <rect width={width} height={height} className={styles.flash} />
          <path transform={`translate(${width * 0.88} ${isWide ? 70 : 24}) scale(${size})`} d="M10 0L0 22h9L4 42 22 15H12L18 0Z" className={styles.bolt} />
        </>
      )}
    </>
  )
}

/** Rain, snow, fog and wind. `isNear` is what falls in front of the garden. */
export function Falling({ width, height, weather, isNear }) {
  const id = useId()
  const { isSnowy, rain, isWindy, ...look } = weatherLook(weather)
  const isFoggy = look.isFoggy && !(isNear && width > 640) // its edge beside the house would show
  const pattern = (name, content) => (
    <>
      <pattern id={`${id}-${name}`} width={TILE} height={TILE} patternUnits="userSpaceOnUse">{content}</pattern>
      <rect y={-TILE} width={width} height={height + TILE} fill={`url(#${id}-${name})`} className={styles[name]} />
    </>
  )
  return (
    <g opacity={isNear ? 1 : 0.7}>
      {rain > 0 && pattern('rain', DROPS.slice(0, rain * 4).map(([x, y]) => <path key={x} d={`M${x} ${y}l-3 14`} className={styles.drop} />))}
      {isSnowy && pattern('snow', DROPS.map(([x, y], i) => <circle key={x} cx={x} cy={y + 6} r={1.4 + i % 3 * 0.6} className={styles.flake} />))}
      {isFoggy && (
        <linearGradient id={`${id}-fog`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#aab4bf" stopOpacity="0" /><stop offset=".5" stopColor="#aab4bf" stopOpacity=".7" /><stop offset="1" stopColor="#aab4bf" stopOpacity="0" />
        </linearGradient>
      )}
      {isFoggy && [-0.06, 0.14, 0.34, 0.54, 0.7, 0.82].map((top, i) => (
        <rect key={top} x={-width * 0.2} y={height * top} width={width * 1.4} height={height * 0.24} fill={`url(#${id}-fog)`} className={styles.fog} style={{ animationDelay: `${i * -4}s` }} />
      ))}
      {isWindy && [0.08, 0.4, 0.7, 0.92].map((top, i) => (
        <path
          key={top} d={`M0 ${height * top}h50q12 0 12-7t-8-6M14 ${height * top + 8}h64`}
          className={styles.wind} style={{ '--far': `${width + 90}px`, animationDelay: `${i * -1.3}s` }}
        />
      ))}
    </g>
  )
}

/** The temperature outside, and the weather in a word. */
export function WeatherLabel({ weather, isShort }) {
  if (!weather) return null
  const text = weatherText(weather.condition)
  return (
    <p className={styles.label}>
      {weather.temperature !== null && <b>{Math.round(weather.temperature)}°</b>}
      {!isShort && <span>{text}</span>}
    </p>
  )
}
