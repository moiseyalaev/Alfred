import styles from './House.module.css'
import { isActive, isOffline } from '../hooks/deviceControls'
import { gradientId, lightColor, wallColor } from '../hooks/lightColors'

// Every set of furniture is drawn 120 wide and at most 84 high. It stands on y = 0, so up is negative.
const SET = 120
const TALLEST = 84
const LAMP = /lamp|bedside|desk|table|floor|night/i

const C = {
  low: '#323845', mid: '#3e4556', light: '#525a6e', pale: '#7b8397', dark: '#10151c',
  wood: '#6b5746', woodDark: '#4f4238', teal: '#3b5466', blue: '#4a6679', sage: '#4f6f5b', leaf: '#3d5b48', pine: '#2f4a40',
  clay: '#8a5f4f', plum: '#655274', mustard: '#8c7745', cream: '#a89f8c', fire: '#d98f4e', screenOn: '#2f5f7a', screen: '#1b2731',
}
const BEDDING = ['teal', 'plum', 'sage', 'clay', 'mustard']

// The walls differ a little too, which tells small rooms apart
const WALLS = {
  master: '#262433', bedroom: '#242738', nursery: '#2a2633', guest: '#22292f', bath: '#1d2b30', toilet: '#1d2b30', laundry: '#1f2a2e',
  kitchen: '#29261f', dining: '#2a2422', pantry: '#29261f', living: '#212a26', library: '#2a2521', study: '#202734', gym: '#25262b',
  play: '#292432', music: '#282330', workshop: '#28251f', hall: '#23262e', stairs: '#23262e', closet: '#272329', server: '#1b2128',
}

const Box = ({ x, y, w, h, r = 2, c = 'mid' }) => <rect x={x} y={y} width={w} height={h} rx={r} fill={C[c]} />
const Shape = ({ d, c = 'mid' }) => <path d={d} fill={C[c]} />
const Line = ({ d, c = 'light', width = 3 }) => (
  <path d={d} fill="none" stroke={C[c]} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />
)
const Dot = ({ x, y, r, c = 'light' }) => <circle cx={x} cy={y} r={r} fill={C[c]} />

const brightness = (lights) => {
  const on = lights.filter(isActive)
  return on.length ? Math.max(...on.map(l => l.level ?? 100)) / 100 : 0
}

/** The light falling from a lamp: a cone that gets wider towards the floor. */
function Beam({ x, from, to = 0, half, light, color = lightColor() }) {
  return (
    <polygon
      points={`${x - 9},${from} ${x + 9},${from} ${x + half},${to} ${x - half},${to}`}
      fill={`url(#${gradientId(color)})`}
      className={styles.glow}
      style={{ opacity: light && 0.4 + light * 0.6 }}
    />
  )
}

const Shade = ({ d, light, color = '#ffdf9e' }) => <path d={d} className={styles.shade} style={light ? { fill: color } : undefined} />

function Screen({ x, y, w, h, isOn }) {
  return (
    <>
      {isOn && <rect x={x - 7} y={y - 7} width={w + 14} height={h + 14} rx={9} className={styles.screenGlow} />}
      <Box x={x} y={y} w={w} h={h} r={3} c="dark" />
      <Box x={x + 2.5} y={y + 2.5} w={w - 5} h={h - 5} r={1} c={isOn ? 'screenOn' : 'screen'} />
    </>
  )
}

const Plant = ({ x }) => (
  <>
    <Shape d={`M${x - 9} -20h18l-4 20h-10Z`} c="clay" />
    <Shape d={`M${x} -20q-17-10-15-32 14 8 15 28 0-28 12-38 7 20-12 42Z`} c="sage" />
  </>
)

const Bed = ({ c, w = 112, pillows = 1 }) => (
  <>
    <Box x={2} y={-50} w={8} h={50} r={3} c="wood" />
    <Box x={8} y={-24} w={w - 8} h={15} r={3} c="cream" />
    {pillows > 1 && <Box x={13} y={-40} w={24} h={14} r={6} c="pale" />}
    <Box x={11} y={-33} w={27} h={12} r={6} c="cream" />
    <Shape d={`M36-24q3-11 15-11h${w - 60}q9 0 9 10v14H36Z`} c={c} />
    <Box x={w - 6} y={-30} w={6} h={30} r={2} c="wood" />
    <Box x={14} y={-10} w={6} h={10} c="woodDark" />
  </>
)

const Sofa = ({ x = 6, w = 96, c }) => (
  <>
    <Box x={x + 4} y={-44} w={w - 8} h={30} r={7} c={c} />
    <Box x={x + 10} y={-24} w={w - 20} h={13} r={4} c="pale" />
    <Box x={x} y={-32} w={14} h={27} r={6} c={c} />
    <Box x={x + w - 14} y={-32} w={14} h={27} r={6} c={c} />
    <Line d={`M${x + 9} -5v4M${x + w - 9} -5v4`} c="woodDark" />
  </>
)

const Shelves = ({ x, w, h, children }) => (
  <>
    <Box x={x} y={-h} w={w} h={h} c="woodDark" />
    {children}
  </>
)

const Books = ({ x, y, count, from = 0 }) => Array.from({ length: count }, (_, i) => (
  <Box key={i} x={x + i * 6} y={y - 13 - (i * 7 + from) % 4} w={5} h={13 + (i * 7 + from) % 4} r={0.5} c={['clay', 'blue', 'mustard', 'sage', 'plum'][(i + from) % 5]} />
))

// Rooms of the same kind take turns, so that two living rooms don't look the same
const LIVING = [
  ({ screen }) => (
    <>
      {screen ?? <><Box x={30} y={-78} w={46} h={24} c="wood" /><Shape d="M33-57l11-13 9 8 8-10 12 15Z" c="sage" /></>}
      <Sofa c="blue" />
      <Plant x={111} />
    </>
  ),
  ({ screen, runs }) => (
    <>
      <Box x={4} y={-54} w={62} h={54} c="light" />
      <Box x={0} y={-59} w={70} h={7} c="wood" />
      <Shape d="M15 0v-25q20-18 40 0V0Z" c="dark" />
      {runs(/fire/) ? <Shape d="M24 0q-4-12 6-20 1 7 5 8 0-9 6-13 9 14 4 25Z" c="fire" /> : <Line d="M24-3h22M28-8h14" c="wood" width={5} />}
      {screen ?? <Dot x={35} y={-71} r={9} c="mustard" />}
      <Sofa x={76} w={44} c="clay" />
    </>
  ),
  ({ screen }) => (
    <>
      <Shelves x={2} w={38} h={76}>
        <Books x={6} y={-54} count={5} /><Books x={6} y={-30} count={5} from={2} /><Books x={6} y={-6} count={5} from={4} />
      </Shelves>
      {screen}
      <Sofa x={48} w={70} c="sage" />
    </>
  ),
]

const Door = ({ x, lock }) => (
  <>
    <Box x={x - 3} y={-83} w={46} h={83} r={1} c="light" />
    <Box x={x} y={-80} w={40} h={80} r={1} c="clay" />
    <Box x={x + 6} y={-73} w={28} h={22} c="fire" r={1} />
    <Box x={x + 6} y={-44} w={28} h={36} c="woodDark" r={1} />
    <circle cx={x + 34} cy={-38} r={4} className={!lock || isOffline(lock) ? styles.knob : isActive(lock) ? styles.unlocked : styles.locked} />
  </>
)

const Washer = ({ x, y, isOn }) => (
  <>
    <Box x={x} y={y - 38} w={40} h={38} r={3} c="pale" />
    <Dot x={x + 20} y={y - 16} r={12} c="dark" /><g className={isOn ? styles.spins : ""}><Dot x={x + 20} y={y - 16} r={8} c="blue" /><Shape d={`M${x + 13} ${y - 16}a7 7 0 0 1 14 0Z`} c={isOn ? "cream" : "teal"} /></g>
    {isOn && <Dot x={x + 33} y={y - 33} r={2.5} c="fire" />}
    <Box x={x + 5} y={y - 35} w={12} h={4} c="light" />
  </>
)

const Crate = ({ x, y, w, h }) => (
  <>
    <Box x={x} y={y - h} w={w} h={h} c="wood" />
    <Box x={x + w / 2 - 4} y={y - h} w={8} h={h} r={0} c="cream" />
  </>
)

const Printer = ({ x, isLit }) => (
  <>
    <Box x={x} y={-22} w={30} h={22} c="wood" />
    <Box x={x} y={-56} w={30} h={34} r={3} c="light" /><Box x={x + 4} y={-50} w={22} h={24} r={1} c={isLit ? 'cream' : 'dark'} />
    <Line d={`M${x + 4}-43h22M${x + 15}-43v5`} c="pale" width={2} /><Box x={x + 10} y={-32} w={10} h={6} r={1} c="sage" />
  </>
)

const FURNITURE = {
  master: ({ variant, wallScreen }) => <>{wallScreen}<Bed c={['plum', 'teal'][variant % 2]} pillows={2} /></>,
  bedroom: ({ variant, wallScreen }) => (
    <>
      {wallScreen}
      <Bed c={BEDDING[(variant + 1) % BEDDING.length]} w={86} />
      <Box x={94} y={-26} w={24} h={26} c="wood" />
      {/* Blocks, a ball or books on the chest */}
      {variant % 3 === 0 && <><Box x={96} y={-36} w={10} h={10} c="clay" /><Box x={106} y={-36} w={10} h={10} c="mustard" /><Box x={101} y={-46} w={10} h={10} c="blue" /></>}
      {variant % 3 === 1 && <><Dot x={106} y={-35} r={9} c="mustard" /><Line d="M97-35h18" c="clay" /></>}
      {variant % 3 === 2 && <Books x={97} y={-26} count={3} />}
    </>
  ),
  guest: ({ printer, wallScreen }) => (
    <>
      {wallScreen}
      <Bed c="sage" w={82} />
      {printer ?? (
        <>
          <Line d="M99-29v-10h11v10" c="pale" />
          <Box x={90} y={-30} w={29} h={27} r={4} c="mustard" />
          <Line d="M97-28v23M112-28v23" c="woodDark" width={2} />
        </>
      )}
    </>
  ),
  nursery: () => (
    <>
      <Line d="M60-84v12M36-72h48M38-72v9M60-72v13M82-72v9" c="pale" width={2} />
      <Dot x={38} y={-60} r={5} c="mustard" /><Dot x={60} y={-56} r={5} c="clay" /><Dot x={82} y={-60} r={5} c="blue" />
      <Box x={18} y={-20} w={84} h={9} c="plum" />
      <Line d="M16-46h88M16-10h88M16-46v45M104-46v45M31-46v36M46-46v36M60-46v36M74-46v36M89-46v36" c="cream" />
    </>
  ),
  bath: () => (
    <>
      <Line d="M12-30v-42q0-8 9-8h9" c="pale" /><Shape d="M23-80h16l4 8H19Z" c="pale" />
      <Line d="M25-66v5M31-66v9M37-66v5" c="blue" width={2} />
      <Shape d="M4-32h78v11q0 16-16 16H20Q4-5 4-21Z" c="cream" />
      <Line d="M18-4v3M68-4v3" c="pale" />
      <Box x={92} y={-74} w={24} h={30} r={12} c="blue" />
      <Box x={88} y={-34} w={32} h={9} r={4} c="cream" /><Box x={100} y={-26} w={8} h={26} c="pale" />
    </>
  ),
  toilet: () => (
    <>
      <Box x={26} y={-54} w={20} h={32} r={3} c="cream" />
      <Shape d="M40-30h42q2 18-17 20l3 10H44l2-10q-8-6-6-20Z" c="cream" />
      <Box x={92} y={-48} w={18} h={13} r={5} c="pale" />
    </>
  ),
  laundry: ({ runs }) => (
    <>
      <Washer x={8} y={0} isOn={runs(/wash/)} /><Washer x={8} y={-40} isOn={runs(/dry/)} />
      <Shape d="M62-30h50l-6 30H68Z" c="mustard" />
      <Shape d="M64-30q3-13 14-9 6-10 16-2 12-4 16 11Z" c="cream" />
      <Line d="M70-20l2 13M87-20v13M104-20l-2 13" c="woodDark" width={2} />
    </>
  ),
  closet: () => (
    <>
      <Line d="M8-76h104M10-76v75M110-76v75" c="wood" />
      {[['clay', 18, 40], ['blue', 40, 48], ['cream', 62, 36], ['plum', 84, 50]].map(([c, x, h]) => (
        <g key={c}><Line d={`M${x + 9}-76v6`} c="pale" width={2} /><Shape d={`M${x}-64l9-7 9 7v${h}h-18Z`} c={c} /></g>
      ))}
      <Box x={24} y={-8} w={24} h={8} r={3} c="woodDark" /><Box x={62} y={-8} w={24} h={8} r={3} c="woodDark" />
    </>
  ),
  pantry: () => (
    <>
      <Shelves x={10} w={100} h={78} />
      {[-54, -29, -4].map((y, row) => (
        <g key={y}>
          <Box x={14} y={y - 20} w={92} h={20} r={0} c="low" />
          {[0, 1, 2, 3, 4].map(i => <Box key={i} x={19 + i * 17} y={y - 12 - (i + row) % 3 * 2} w={12} h={12 + (i + row) % 3 * 2} r={3} c={['clay', 'sage', 'cream', 'mustard'][(i + row) % 4]} />)}
        </g>
      ))}
    </>
  ),
  server: () => (
    <>
      <Box x={32} y={-82} w={56} h={82} r={3} c="dark" />
      {[0, 1, 2, 3, 4].map(i => (
        <g key={i}><Box x={37} y={-77 + i * 15} w={46} h={11} r={1} c="low" /><Dot x={43} y={-71.5 + i * 15} r={2} c="sage" /><Dot x={50} y={-71.5 + i * 15} r={2} c={i % 2 ? 'fire' : 'sage'} /><Line d={`M60 ${-71.5 + i * 15}h18`} width={2} /></g>
      ))}
    </>
  ),
  workshop: () => (
    <>
      <Box x={16} y={-82} w={88} h={34} c="woodDark" />
      <Line d="M30-76v20M25-76h10M52-76v14M88-76v20" c="pale" /><Shape d="M46-62h12l-6 9Z" c="pale" /><Dot x={72} y={-65} r={8} c="clay" />
      <Box x={4} y={-36} w={112} h={8} c="wood" />
      <Box x={12} y={-28} w={7} h={28} c="woodDark" /><Box x={101} y={-28} w={7} h={28} c="woodDark" />
      <Box x={32} y={-20} w={34} h={20} c="clay" /><Line d="M43-21v-4h12v4" c="pale" width={2} />
    </>
  ),
  gym: () => (
    <>
      <Line d="M12-6h64M66-8l14-56h-16" c="light" width={6} /><Line d="M12-5h64" c="dark" width={4} />
      <Box x={58} y={-70} w={16} h={12} c="blue" />
      <Line d="M86-18h32" c="pale" width={4} />
      <Box x={86} y={-29} w={7} h={22} c="clay" /><Box x={111} y={-29} w={7} h={22} c="clay" />
      <Line d="M90-5v4M114-5v4" />
    </>
  ),
  play: ({ runs }) => (
    <>
      <Shape d="M12 0v-72l8-9h32v26l-7 8 9 9V0Z" c="plum" />
      <Screen x={19} y={-72} w={27} h={20} isOn={runs(/game|arcade|console|play ?station|xbox|switch|\btv\b/)} />
      <Dot x={27} y={-41} r={3} c="fire" /><Dot x={38} y={-41} r={3} c="mustard" />
      <Box x={66} y={-18} w={18} h={18} c="clay" /><Box x={85} y={-18} w={18} h={18} c="blue" /><Box x={75} y={-36} w={18} h={18} c="mustard" />
      <Dot x={111} y={-8} r={8} c="sage" />
    </>
  ),
  music: () => (
    <>
      <Box x={8} y={-54} w={70} h={54} r={3} c="woodDark" />
      <Box x={4} y={-32} w={78} h={8} c="cream" />
      {[0, 1, 2, 3, 4, 5, 6].map(i => <Box key={i} x={10 + i * 10} y={-32} w={4} h={5} r={0} c="dark" />)}
      <Line d="M101-82v36" c="wood" width={5} />
      <Dot x={101} y={-30} r={12} c="mustard" /><Dot x={101} y={-15} r={15} c="mustard" /><Dot x={101} y={-25} r={5} c="dark" />
    </>
  ),
  library: () => (
    <>
      <Shelves x={2} w={66} h={82}>
        {[-60, -33, -6].map((y, i) => <Books key={y} x={6} y={y} count={9} from={i * 2} />)}
      </Shelves>
      <Sofa x={76} w={43} c="clay" />
    </>
  ),
  study: ({ runs }) => (
    <>
      <Box x={4} y={-40} w={92} h={6} c="wood" />
      <Box x={8} y={-34} w={22} h={34} c="woodDark" /><Line d="M14-24h10M14-11h10" c="wood" width={2} /><Box x={88} y={-34} w={5} h={34} c="wood" />
      <Screen x={34} y={-76} w={44} h={28} isOn={runs(/monitor|screen|display|computer|\bpc\b|\bmac|laptop|\btv\b/)} /><Box x={53} y={-48} w={6} h={8} c="light" />
      <Box x={100} y={-54} w={7} h={30} r={3} c="teal" /><Box x={76} y={-25} w={31} h={7} r={3} c="teal" /><Line d="M92-18v14M82-2h20" />
      <Box x={10} y={-53} w={9} h={13} c="clay" />
    </>
  ),
  kitchen: ({ runs }) => (
    <>
      <Box x={84} y={-82} w={34} h={82} r={4} c="pale" /><Line d="M84-52h34" c="low" width={2} /><Line d="M90-72v12M90-44v16" c="low" />
      <Box x={2} y={-38} w={80} h={38} c="wood" /><Box x={0} y={-42} w={83} h={6} c="cream" />
      <Box x={28} y={-34} w={28} h={28} c="dark" /><Box x={32} y={-26} w={20} h={14} c={runs(/oven|stove|range|cook/) ? 'fire' : 'low'} />
      <Line d="M14-30v20M69-30v20" c="woodDark" width={2} />
      <Shape d="M26-82h32v8l8 10H18l8-10Z" c="light" />
      <Box x={32} y={-54} w={20} h={12} c="clay" /><Line d="M52-50h10" c="clay" />
      <Box x={8} y={-60} w={14} h={18} c="dark" /><Box x={11} y={-51} w={8} h={8} r={1} c={runs(/coffee|espresso|kettle/) ? 'fire' : 'light'} />
      {runs(/coffee|espresso|kettle/) && <path d="M12-64q-4-5 0-9t0-9M18-64q-4-5 0-9t0-9" className={styles.steam} />}
    </>
  ),
  dining: () => (
    <>
      <Line d="M10-62v61M10-28h20v27M110-62v61M110-28H90v27" c="wood" width={5} />
      <Box x={24} y={-42} w={72} h={7} c="cream" /><Box x={56} y={-35} w={8} h={33} c="wood" /><Box x={44} y={-4} w={32} h={4} c="wood" />
      <Shape d="M46-52h28q-2 10-14 10t-14-10Z" c="teal" /><Dot x={54} y={-54} r={5} c="clay" /><Dot x={65} y={-55} r={5} c="mustard" />
    </>
  ),
  stairs: () => (
    <>
      <Shape d="M6 0v-12h18v-12h18v-12h18v-12h18v-12h18v-12h20V0Z" c="wood" />
      <Line d="M8-40L104-84M14-14v-26M50-38v-20M86-62v-16" c="cream" />
    </>
  ),
  hall: ({ lock }) => (
    <>
      <Door x={12} lock={lock} />
      <Line d="M90-80v79M78-1h24M90-74l-13-6M90-74l13-6M90-60l-12-5" c="wood" /><Shape d="M97-76q14 4 11 36H94q0-24 3-36Z" c="teal" />
    </>
  ),
  storage: ({ printer }) => (
    <>
      <Crate x={8} y={0} w={44} h={34} /><Crate x={58} y={0} w={52} h={40} /><Crate x={18} y={-34} w={34} h={26} />{!printer && <Crate x={68} y={-40} w={30} h={22} />}
    </>
  ),
  other: () => (
    <>
      <Box x={36} y={-78} w={38} h={28} c="wood" /><Box x={40} y={-74} w={30} h={20} r={1} c="teal" />
      <Sofa x={6} w={56} c="mustard" />
      <Box x={70} y={-24} w={20} h={4} c="wood" /><Line d="M80-20v18" c="wood" />
      <Plant x={107} />
    </>
  ),
}
FURNITURE.living = ({ variant, ...rest }) => LIVING[variant % LIVING.length](rest)

function Window({ x, y, blinds }) {
  const closed = blinds ? (blinds.state === 'closed' ? 1 : 1 - (blinds.level ?? 100) / 100) : 0
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect width={34} height={36} className={styles.glass} />
      <g className={styles.blinds} style={{ transform: `scaleY(${closed})` }}>
        {[0, 1, 2, 3, 4, 5].map(i => <Box key={i} x={0} y={i * 6} w={34} h={5} r={0} c="pale" />)}
      </g>
      <path d="M17 0v36" className={styles.frame} style={{ opacity: 1 - closed }} />
      <rect width={34} height={36} rx={1} className={styles.frame} />
    </g>
  )
}

const NO_WINDOW = new Set(['closet', 'pantry', 'server', 'storage'])

const PRINTER = /3d print|printer|\b[apx][12][scm]\b|\bx1c?\b|\bprusa|\bender/i
const SCREEN = /\btv\b|television|screen|chromecast|display|projector/i
const MOST_LAMPS = 3 // hanging from one ceiling

/** One light under the ceiling, as bright and in the color it really has. */
function Pendant({ x, y, top, half, device }) {
  const light = brightness([device])
  const color = lightColor(device)
  return (
    <>
      <Line d={`M${x} ${-top}V${y + 3}`} width={2} />
      <Beam x={x} from={y + 12} half={half} light={light} color={color} />
      <Shade d={`M${x - 11} ${y + 13}q1-11 11-11t11 11Z`} light={light} color={color} />
    </>
  )
}

const CeilingFan = ({ x, y, top, isOn }) => (
  <>
    <Line d={`M${x} ${-top}V${y + 4}`} width={2} />
    <g className={isOn ? styles.fan : ''}><Box x={x - 24} y={y + 4} w={48} h={4} c="cream" /></g>
    <Dot x={x} y={y + 6} r={4} c="pale" />
  </>
)

function Inside({ kind, variant, w, h, top, devices }) {
  const isPrinter = devices.some(d => PRINTER.test(d.name))
  const chamber = (light) => PRINTER.test(light.name) || /chamber/i.test(light.name)
  const lights = devices.filter(d => d.kind === 'light')
  const hanging = lights.filter(l => !chamber(l))
  const isLamp = (light) => LAMP.test(light.name) && !/ceiling|pendant/i.test(light.name)
  const player = devices.find(d => d.kind === 'media_player' && SCREEN.test(`${d.name} ${d.device_class ?? ''}`))
  const blinds = devices.find(d => d.kind === 'cover' && d.device_class !== 'door')
  const Set = FURNITURE[kind] ?? FURNITURE.other

  const scale = Math.min((w - 6) / SET, (h - top) / (TALLEST + 6))
  const width = w / scale
  const height = (h - top) / scale // from the floor to the name
  const hasSide = width > SET + 64 // room for a window and a lamp beside the furniture
  const left = hasSide ? (width - SET - 50) / 2 + 50 : (width - SET) / 2
  const isHigh = height > TALLEST + 50
  const hasWindow = !NO_WINDOW.has(kind) && (hasSide || isHigh)

  const floorLamp = hasSide ? hanging.find(isLamp) : null
  // Those that are on come first, when there are too many to draw
  const above = [
    ...devices.filter(d => d.kind === 'fan').slice(0, 1),
    ...hanging.filter(l => l !== floorLamp).sort((a, b) => isActive(b) - isActive(a)),
  ].slice(0, MOST_LAMPS)
  const from = hasWindow && !hasSide ? left + 58 : left + 8
  const spot = (i) => from + (left + SET - from) * (i + 0.5) / above.length
  const brightest = lights.filter(isActive).sort((a, b) => (b.level ?? 100) - (a.level ?? 100))[0]
  const light = brightness(lights)
  const isPlaying = player?.state === 'playing'

  return (
    <>
      <rect width={w} height={h} fill={WALLS[kind] ?? '#22252d'} />
      <rect width={w} height={h} className={styles.warm} style={{ fill: wallColor(brightest), opacity: light && 0.12 + light * 0.16 }} />
      <g transform={`translate(0 ${h}) scale(${scale})`}>
        {hasWindow && <Window x={hasSide ? left - 47 : left + 10} y={hasSide ? -80 : -TALLEST - 42} blinds={blinds} />}
        <g transform={`translate(${left} 0)`}>
          <Set
            variant={variant}
            lock={devices.find(d => d.kind === 'lock')}
            runs={words => devices.some(d => ['switch', 'media_player', 'climate', 'fan', 'light'].includes(d.kind) && isActive(d) && words.test(d.name.toLowerCase()))}
            printer={isPrinter ? <Printer x={88} isLit={brightness(lights.filter(chamber)) > 0} /> : null}
            wallScreen={player && <Screen x={56} y={-78} w={46} h={28} isOn={isPlaying} />}
            screen={player ? <Screen x={[28, 14, 60][variant % 3]} y={-84} w={[48, 42, 48][variant % 3]} h={[29, 22, 29][variant % 3]} isOn={isPlaying} /> : null}
          />
          {isPrinter && kind !== 'guest' && <Printer x={88} isLit={brightness(lights.filter(chamber)) > 0} />}
        </g>
        {floorLamp && (
          <>
            <Beam x={left - 26} from={-36} half={24} light={brightness([floorLamp])} color={lightColor(floorLamp)} />
            <Line d={`M${left - 26} -36v35M${left - 34} -1h16`} />
            <Shade d={`M${left - 33} -52h14l6 17h-26Z`} light={brightness([floorLamp])} color={lightColor(floorLamp)} />
          </>
        )}
        {above.map((device, i) => device.kind === 'fan'
          ? <CeilingFan key={device.id} x={spot(i)} y={-height} top={height + top / scale} isOn={isActive(device)} />
          : <Pendant key={device.id} x={spot(i)} y={-height} top={height + top / scale} half={above.length > 1 ? 30 : 42} device={device} />)}
      </g>
    </>
  )
}

const Car = ({ x }) => (
  <g transform={`translate(${x} 0)`}>
    <Shape d="M2-5q0-16 13-18l12-17q3-5 9-5h27q6 0 9 5l11 17q14 2 14 18v2H2Z" c="teal" />
    <Shape d="M31-25l7-14h22l9 14Z" c="blue" />
    <Dot x={23} y={-8} r={8} c="dark" /><Dot x={76} y={-8} r={8} c="dark" /><Dot x={23} y={-8} r={3} c="pale" /><Dot x={76} y={-8} r={3} c="pale" />
  </g>
)

function Garage({ w, h, top, door, light, color }) {
  const isOpen = door ? isActive(door) : false
  const scale = Math.min((w - 6) / SET, (h - top) / TALLEST)
  const [width, height] = [w / scale, Math.min((h - top) / scale, 76)]
  const span = Math.min(width - 12, 150) // a wide lawn doesn't get a wider garage
  const x = (width - span) / 2
  return (
    <>
      <rect x={(x - 6) * scale} width={(span + 12) * scale} height={h} fill="#262b35" />
      <g transform={`translate(0 ${h}) scale(${scale})`}>
        <Box x={x} y={-height} w={span} h={height} r={0} c="dark" />
        <Car x={(width - 98) / 2} />
        <Beam x={width / 2} from={-height} half={span / 2} light={light} color={color} />
        <g className={styles.garageDoor} style={{ transform: `scaleY(${isOpen ? 0.12 : 1})` }}>
          <Box x={x} y={-height} w={span} h={height} r={0} c="light" />
          {[1, 2, 3].map(i => <Line key={i} d={`M${x} ${-height + i * height / 4}h${span}`} c="low" width={2} />)}
          {[0, 1, 2, 3].map(i => <Box key={i} x={x + span * (i + 0.18) / 4} y={-height + 5} w={span * 0.16} h={height / 4 - 9} r={1} c="blue" />)}
        </g>
      </g>
    </>
  )
}

const Tree = ({ x }) => (
  <g className={styles.tree} style={{ transformOrigin: `${x}px 0` }}>
    <Box x={x - 4} y={-34} w={8} h={34} c="woodDark" />
    <Dot x={x} y={-56} r={24} c="leaf" /><Dot x={x + 17} y={-42} r={15} c="leaf" /><Dot x={x - 8} y={-62} r={12} c="sage" />
  </g>
)
const Fence = ({ x, count }) => (
  <>
    <Line d={`M${x}-17h${count * 11}M${x}-8h${count * 11}`} c="wood" width={2.5} />
    {Array.from({ length: count }, (_, i) => <Shape key={i} d={`M${x + 2 + i * 11} 0v-21l3.500-4 3.500 4V0Z`} c="wood" />)}
  </>
)

const Pine = ({ x }) => (
  <g className={styles.tree} style={{ transformOrigin: `${x}px 0` }}>
    <Box x={x - 3} y={-14} w={6} h={14} c="woodDark" />
    <Shape d={`M${x} -84l15 27h-7l12 22h-8l12 23H${x - 24}l12-23h-8l12-22h-7Z`} c="pine" />
  </g>
)
const Bush = ({ x }) => <Shape d={`M${x - 18} 0q-3-13 9-14 4-10 14-5 13-2 13 19Z`} c="sage" />
const Flower = ({ x, y = -13, c }) => (
  <><Line d={`M${x} 0V${y}M${x} -3l4-4`} c="sage" width={2} /><Dot x={x} y={y} r={3.5} c={c} /><Dot x={x} y={y} r={1.3} c="cream" /></>
)
/** A raised bed with vegetables and flowers. */
const GardenBed = ({ x }) => (
  <>
    <g transform={`translate(${x} -10)`}>
      <Flower x={6} y={-17} c="plum" /><Flower x={15} y={-12} c="mustard" />
      <Line d="M28 0v-25" c="wood" width={2} />
      <Shape d="M28 0q-10-4-7-13 0-9 7-11 8 3 7 12 2 8-7 12Z" c="sage" />
      <Dot x={25} y={-9} r={2.5} c="clay" /><Dot x={31} y={-14} r={2.5} c="clay" /><Dot x={27} y={-18} r={2.5} c="clay" />
      <Flower x={41} y={-13} c="clay" /><Flower x={49} y={-18} c="mustard" />
    </g>
    <Box x={x} y={-12} w={55} h={12} c="wood" /><Line d={`M${x + 3} -6h49`} c="woodDark" width={1.5} />
  </>
)

const PLANTS = [[Pine, 0.95], [Tree, 0.8], [Bush, 0.9], [Pine, 0.7], [Tree, 1]]
const FLOWERS = ['clay', 'mustard', 'plum', 'cream']

/** Trees, bushes and flowers on the lawn from `x` on, `w` wide. Drawn behind the house and what stands beside it. */
export function Garden({ x, w, ground, size = 1 }) {
  const step = 46 * size
  return (
    <g transform={`translate(${x} ${ground})`}>
      {Array.from({ length: Math.ceil(w / step) }, (_, i) => {
        const [Planted, scale] = PLANTS[i % PLANTS.length]
        return (
          <g key={i} transform={`translate(${(i + 0.45) * step} ${-(6 + i * 5 % 9) * size}) scale(${scale * size})`}><Planted x={0} /></g>
        )
      })}
      {Array.from({ length: Math.floor(w / (step / 3)) }, (_, i) => i % 4 !== 3 && (
        <g key={i} transform={`translate(${(i + 0.5) * step / 3} 0) scale(${size * 0.8})`}><Flower x={0} y={-10 - i * 5 % 7} c={FLOWERS[i % 3 + (i >> 2) % 2]} /></g>
      ))}
    </g>
  )
}

const OUTDOORS = {
  yard: ({ variant }) => variant % 2 === 0
    ? <><Fence x={2} count={4} /><Tree x={26} /><GardenBed x={46} /></>
    : <><Shape d="M4 0q2-26 20-24 8-14 24-4 20-6 22 28Z" c="leaf" /><Dot x={22} y={-14} r={4} c="clay" /><Dot x={38} y={-20} r={4} c="mustard" /><Dot x={54} y={-12} r={4} c="plum" /><Tree x={84} /></>,
  patio: () => (
    <>
      <Shape d="M8-54q44-42 88 0Z" c="clay" /><Line d="M52-74v72" c="wood" />
      <Box x={26} y={-28} w={52} h={5} c="cream" />
      <Line d="M10-38l4 22h16M14-16v15M29-16v15M94-38l-4 22H74M90-16v15M75-16v15" c="pale" />
    </>
  ),
  porch: () => (
    <>
      <Line d="M12-42h76M14-42v41M86-42v41M12-32h76" c="wood" width={4} /><Box x={8} y={-20} w={84} h={6} c="wood" />
    </>
  ),
  driveway: () => <Car x={2} />,
  pool: () => (
    <>
      <Shape d="M2 0q6-16 26-16h50q20 0 26 16Z" c="blue" /><Line d="M22-6q6-5 12 0t12 0 12 0 12 0" c="pale" width={2} />
      <Line d="M76-6v-40q0-7 7-7M92-6v-40q0-7 7-7M76-34h16M76-22h16" c="pale" />
    </>
  ),
}

function Outside({ kind, variant, w, h, top, lights }) {
  const Set = OUTDOORS[kind] ?? OUTDOORS.yard
  const scale = Math.min((w - 6) / SET, (h - top) / TALLEST)
  const left = (w / scale - SET) / 2
  const light = brightness(lights)
  return (
    <g transform={`translate(${left * scale} ${h}) scale(${scale})`}>
      <Set variant={variant} />
      {lights.length > 0 && (
        <>
          <Beam x={110} from={-48} half={26} light={light} color={lightColor(lights.find(isActive))} />
          <Line d="M110-46V-1" />
          <Shade d="M103-48l2-15h10l2 15Z" light={light} />
        </>
      )}
    </g>
  )
}

/** What stands in one room, lit by the lights that are on. The room's name covers the `top`; 0 leaves the furniture out. */
export default function RoomScene({ kind, variant, w, h, top, room }) {
  const { devices } = room
  const door = devices.find(d => d.kind === 'cover' && d.device_class === 'garage')
  const lights = devices.filter(d => d.kind === 'light')
  if (!top) {
    const light = brightness(lights)
    return (
      <>
        {!OUTDOORS[kind] && <rect width={w} height={h} fill={WALLS[kind] ?? '#22252d'} />}
        <rect width={w} height={h} rx={3} className={styles.warm} style={{ fill: wallColor(lights.find(isActive)), opacity: light && (OUTDOORS[kind] ? 0.15 : 0.2 + light * 0.2) }} />
      </>
    )
  }
  if (kind === 'attic') return <rect width={w} height={h} rx={3} className={styles.attic} />
  if (kind === 'garage' || (OUTDOORS[kind] && door)) return <Garage w={w} h={h} top={top} door={door} light={brightness(lights)} color={lightColor(lights.find(isActive))} />
  if (OUTDOORS[kind]) return <Outside kind={kind} variant={variant} w={w} h={h} top={top} lights={lights} />
  return <Inside kind={kind} variant={variant} w={w} h={h} top={top} devices={devices} />
}
