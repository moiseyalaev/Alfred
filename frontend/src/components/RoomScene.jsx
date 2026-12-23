import styles from './House.module.css'
import { isActive, isOffline } from '../hooks/deviceControls'
import { ROW } from '../hooks/housePlan'

const SET = 200 // the width every set of furniture is drawn for
const LAMP = /lamp|bedside|desk|table|floor|night/i

const Box = ({ x, y, w, h, r = 2, as = 'mid' }) => (
  <rect x={x} y={y} width={w} height={h} rx={r} className={styles[as]} />
)

const brightness = (lights) => {
  const on = lights.filter(isActive)
  return on.length ? Math.max(...on.map(l => l.level ?? 100)) / 100 : 0
}

/** The light falling from a lamp: a cone that gets wider towards the floor. */
function Beam({ x, from, to, half, light }) {
  return (
    <polygon
      points={`${x - 13},${from} ${x + 13},${from} ${x + half},${to} ${x - half},${to}`}
      fill="url(#house-light)"
      className={styles.glow}
      style={{ opacity: light && 0.4 + light * 0.6 }}
    />
  )
}

const Shade = ({ d, light }) => <path d={d} className={light ? styles.shadeOn : styles.shade} />

function Pendant({ x, floor, light }) {
  return (
    <>
      <path d={`M${x} 0V26`} className={styles.line} />
      <Beam x={x} from={41} to={floor} half={54} light={light} />
      <Shade d={`M${x - 16} 42q2-16 16-16t16 16Z`} light={light} />
    </>
  )
}

function TableLamp({ x, y, light }) {
  return (
    <>
      <Beam x={x} from={y - 20} to={ROW} half={34} light={light} />
      <path d={`M${x} ${y - 20}V${y}M${x - 7} ${y}h14`} className={styles.line} />
      <Shade d={`M${x - 8} ${y - 38}h16l6 19h-28Z`} light={light} />
    </>
  )
}

function FloorLamp({ x, light }) {
  return (
    <>
      <Beam x={x} from={76} to={ROW} half={34} light={light} />
      <path d={`M${x} 74V170M${x - 12} 170h24`} className={styles.line} />
      <Shade d={`M${x - 11} 50h22l9 26h-40Z`} light={light} />
    </>
  )
}

function Window({ blinds }) {
  const closed = blinds ? (blinds.state === 'closed' ? 1 : 1 - (blinds.level ?? 100) / 100) : 0
  return (
    <>
      <Box x={20} y={40} w={50} h={56} as="glass" />
      <g className={styles.blinds} style={{ transform: `scaleY(${closed})` }}>
        {[0, 1, 2, 3, 4, 5, 6].map(i => <Box key={i} x={20} y={40 + i * 8} w={50} h={7} r={0} as="light" />)}
      </g>
      <rect x={18} y={38} width={54} height={60} rx={2} className={styles.frame} />
    </>
  )
}

function Door({ x, lock }) {
  const knob = !lock ? styles.light : isOffline(lock) ? styles.dark : isActive(lock) ? styles.unlocked : styles.locked
  return (
    <>
      <Box x={x} y={58} w={54} h={112} as="teal" />
      <Box x={x + 8} y={67} w={38} h={38} as="tealLight" />
      <Box x={x + 8} y={114} w={38} h={46} as="tealLight" />
      <circle cx={x + 47} cy={112} r={4.5} className={knob} />
    </>
  )
}

function Screen({ x, y, w, h, isOn }) {
  return (
    <>
      <Box x={x} y={y} w={w} h={h} r={3} as="dark" />
      <Box x={x + 3} y={y + 3} w={w - 6} h={h - 6} r={1} as={isOn ? 'screenOn' : 'screen'} />
    </>
  )
}

// Each set stands on y = 170. `lamp` draws the room's lamp, if it has one.
const FURNITURE = {
  bedroom: ({ lamp }) => (
    <>
      <Box x={14} y={102} w={7} h={68} as="light" />
      <Box x={20} y={134} w={116} h={22} r={4} />
      <Box x={24} y={122} w={34} h={14} r={6} as="light" />
      <path d="M58 136q4-12 18-12h52q9 0 9 11v18H58Z" className={styles.teal} />
      <Box x={129} y={154} w={8} h={16} as="light" />
      <Box x={156} y={140} w={32} h={30} as="low" />
      {lamp(172, 140, TableLamp)}
    </>
  ),
  living: ({ lamp, isPlaying, hasPlayer }) => (
    <>
      {hasPlayer && <Screen x={92} y={62} w={60} h={34} isOn={isPlaying} />}
      <Box x={20} y={108} w={116} h={34} r={8} />
      <Box x={12} y={124} w={17} h={38} r={6} as="light" />
      <Box x={127} y={124} w={17} h={38} r={6} as="light" />
      <Box x={27} y={132} w={102} h={24} r={5} as="cushion" />
      <Box x={22} y={158} w={7} h={12} as="low" />
      <Box x={127} y={158} w={7} h={12} as="low" />
      {lamp(172, 170, FloorLamp)}
    </>
  ),
  kitchen: ({ lamp }) => (
    <>
      <Box x={148} y={50} w={42} h={120} r={4} />
      <path d="M148 92h42" className={styles.seam} />
      <Box x={180} y={64} w={3} h={18} as="light" />
      <Box x={16} y={122} w={122} h={48} as="low" />
      <Box x={12} y={116} w={130} h={7} as="light" />
      <path d="M57 124v46M98 124v46" className={styles.seam} />
      <Box x={78} y={90} w={24} h={26} r={3} as="dark" />
      <Box x={84} y={101} w={12} h={12} r={1} as="light" />
      {lamp(122, 116, TableLamp)}
    </>
  ),
  study: ({ lamp }) => (
    <>
      <Box x={14} y={108} w={44} h={62} as="low" />
      {[0, 1].map(row => [0, 1, 2, 3, 4].map(i => (
        <Box key={`${row}${i}`} x={18 + i * 7.6} y={112 + row * 29} w={6} h={24} r={0} as={['book1', 'book2', 'book3'][(i + row) % 3]} />
      )))}
      <Box x={72} y={120} w={118} h={7} as="light" />
      <Box x={78} y={127} w={6} h={43} />
      <Box x={178} y={127} w={6} h={43} />
      <Screen x={92} y={78} w={54} h={34} isOn />
      <Box x={116} y={112} w={6} h={8} as="light" />
      {lamp(170, 120, TableLamp)}
    </>
  ),
  hall: ({ lamp, lock }) => (
    <>
      <Door x={20} lock={lock} />
      <path d="M176 84V170M162 170h28M176 92h15M176 104h-14" className={styles.line} />
      <Box x={98} y={130} w={46} h={5} as="light" />
      <path d="M103 135v35M139 135v35" className={styles.line} />
      {lamp(120, 130, TableLamp)}
    </>
  ),
  bath: ({ lamp }) => (
    <>
      <path d="M14 124h112v18q0 20-20 20H34q-20 0-20-20Z" className={styles.light} />
      <path d="M24 124v-14q0-9 10-9" className={styles.line} />
      <Box x={150} y={122} w={40} h={12} r={5} as="light" />
      <Box x={165} y={134} w={9} h={36} />
      <Box x={153} y={66} w={34} h={42} r={17} as="glass" />
      {lamp(138, 170, FloorLamp)}
    </>
  ),
  laundry: ({ lamp }) => (
    <>
      {[16, 84].map(x => (
        <g key={x}>
          <Box x={x} y={104} w={60} h={66} r={4} as="light" />
          <circle cx={x + 30} cy={142} r={19} className={styles.dark} />
          <circle cx={x + 30} cy={142} r={13} className={styles.teal} />
        </g>
      ))}
      {lamp(172, 170, FloorLamp)}
    </>
  ),
  dining: ({ lamp }) => (
    <>
      <Box x={36} y={122} w={104} h={7} as="light" />
      <path d="M50 129v41M126 129v41" className={styles.line} />
      <path d="M18 98v72M18 136h20v34M158 98v72M158 136h-20v34" className={styles.line} />
      <path d="M78 122q-3-16 10-16t10 16Z" className={styles.teal} />
      {lamp(180, 170, FloorLamp)}
    </>
  ),
  other: ({ lamp }) => (
    <>
      <Box x={26} y={106} w={66} h={48} r={12} />
      <Box x={16} y={126} w={17} h={34} r={7} as="light" />
      <Box x={85} y={126} w={17} h={34} r={7} as="light" />
      <Box x={33} y={134} w={52} h={20} r={5} as="cushion" />
      <path d="M126 170l-5-26h28l-5 26Z" className={styles.light} />
      <path d="M135 144q-20-14-18-40 18 10 18 40 0-34 14-50 10 26-14 50Z" className={styles.plant} />
      {lamp(176, 170, FloorLamp)}
    </>
  ),
}

function Inside({ kind, w, h, devices }) {
  const lights = devices.filter(d => d.kind === 'light')
  const isLamp = (light) => LAMP.test(light.name) && !/ceiling|pendant/i.test(light.name)
  const above = brightness(lights.filter(l => !isLamp(l)))
  const lamps = lights.filter(isLamp)
  const player = devices.find(d => d.kind === 'media_player')
  const Set = FURNITURE[kind] ?? FURNITURE.other
  const scale = Math.min(1, w / SET)
  return (
    <>
      <rect width={w} height={h} className={styles.warm} style={{ opacity: brightness(lights) && 0.35 + brightness(lights) * 0.65 }} />
      <g transform={`translate(${(w - SET * scale) / 2} ${h - ROW * scale}) scale(${scale})`}>
        {kind !== 'hall' && kind !== 'bath' && <Window blinds={devices.find(d => d.kind === 'cover' && d.device_class !== 'door')} />}
        <Set
          lock={devices.find(d => d.kind === 'lock')}
          hasPlayer={!!player}
          isPlaying={player?.state === 'playing'}
          lamp={(x, y, Lamp) => lamps.length > 0 && <Lamp x={x} y={y} light={brightness(lamps)} />}
        />
      </g>
      {lights.length > lamps.length && <Pendant x={w * 0.66} floor={h} light={above} />}
    </>
  )
}

function Garage({ w, h, door, light }) {
  const isOpen = door ? isActive(door) : false
  return (
    <>
      <path d={`M-4 0H${w}v14H-4Z`} className={styles.roofLight} />
      <Box x={0} y={14} w={w - 8} h={h - 14} r={0} as="wall" />
      <Box x={12} y={34} w={w - 32} h={h - 34} r={0} as="dark" />
      <g transform={`translate(${(w - 8) / 2 - 62} ${h - 74})`}>
        <path d="M2 58q0-22 17-24l15-24q4-6 11-6h34q8 0 12 6l14 24q17 2 17 24v6H2Z" className={styles.teal} />
        <path d="M38 34l9-19h29l12 19Z" className={styles.tealLight} />
        <circle cx="28" cy="63" r="11" className={styles.tire} /><circle cx="96" cy="63" r="11" className={styles.tire} />
      </g>
      <Beam x={(w - 8) / 2} from={34} to={h} half={62} light={light} />
      <g className={styles.garageDoor} style={{ transform: `scaleY(${isOpen ? 0.12 : 1})` }}>
        <Box x={12} y={34} w={w - 32} h={h - 34} r={0} />
        {[1, 2, 3].map(i => <path key={i} d={`M12 ${34 + i * (h - 34) / 4}h${w - 32}`} className={styles.seam} />)}
      </g>
    </>
  )
}

function Garden({ w, h, light }) {
  return (
    <>
      <Box x={w * 0.3 - 4} y={h - 50} w={8} h={50} as="low" />
      <circle cx={w * 0.3} cy={h - 74} r={34} className={styles.plant} />
      <circle cx={w * 0.3 + 20} cy={h - 56} r={20} className={styles.plant} />
      <Beam x={w * 0.72} from={h - 92} to={h} half={34} light={light} />
      <path d={`M${w * 0.72} ${h - 88}V${h}`} className={styles.line} />
      <Shade d={`M${w * 0.72 - 9} ${h - 90}l3-20h12l3 20Z`} light={light} />
    </>
  )
}

/** What stands in one room, lit by the lights that are on. */
export default function RoomScene({ kind, w, h, room }) {
  const { devices } = room
  const door = devices.find(d => d.kind === 'cover' && d.device_class === 'garage')
  const light = brightness(devices.filter(d => d.kind === 'light'))
  if (kind === 'attic') return <rect width={w} height={h} rx={3} className={styles.attic} />
  if (kind === 'garage' || (kind === 'outside' && door)) return <Garage w={w} h={h} door={door} light={light} />
  if (kind === 'outside') return <Garden w={w} h={h} light={light} />
  return <Inside kind={kind} w={w} h={h} devices={devices} />
}
