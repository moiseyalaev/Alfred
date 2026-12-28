import {
  Blinds, Droplets, Fan, Lightbulb, Lock, LockOpen, Minus, Plug, Plus, Speaker, Thermometer, Warehouse,
} from 'lucide-react'
import { buttonOf, isActive, isEntry, isOffline, isSwitch, powerService, stateText } from '../hooks/deviceControls'
import useSettled from '../hooks/useSettled'
import styles from './DeviceRow.module.css'

const ICONS = {
  light: Lightbulb, switch: Plug, fan: Fan, climate: Thermometer, media_player: Speaker, valve: Droplets, humidifier: Droplets,
}

export function DeviceIcon({ device, className, ...place }) {
  let Icon = ICONS[device.kind] ?? Plug
  if (device.kind === 'lock') Icon = isActive(device) ? LockOpen : Lock
  if (device.kind === 'cover') Icon = isEntry(device) ? Warehouse : Blinds
  return <Icon size={18} className={className} {...place} aria-hidden="true" />
}

function Target({ device, name, onPress }) {
  const [target, setTarget] = useSettled(
    device.target, temperature => onPress([device.id], 'set_temperature', { temperature }), 700)
  const step = Math.max(device.step, 0.5)
  const change = (by) => {
    const next = Math.round((target + by) * 10) / 10
    setTarget(Math.min(device.max ?? 99, Math.max(device.min ?? 0, next)))
  }
  return (
    <span className={styles.target}>
      <button type="button" className={styles.button} onClick={() => change(-step)} aria-label={`${name}: cooler`}><Minus size={16} /></button>
      <output className={styles.degrees}>{target}°</output>
      <button type="button" className={styles.button} onClick={() => change(step)} aria-label={`${name}: warmer`}><Plus size={16} /></button>
    </span>
  )
}

/** One device: what it is doing, and the control that suits it. */
export default function DeviceRow({ device, name, onPress }) {
  const [level, setLevel] = useSettled(
    device.level ?? 100, brightness => onPress([device.id], 'turn_on', { brightness_pct: brightness }), 300)
  const canUse = device.may_use && !isOffline(device)
  const isOn = isActive(device)
  const button = buttonOf(device)
  const hasTarget = device.kind === 'climate' && device.state !== 'off'
  const tone = isEntry(device) ? (isOn ? styles.open : styles.safe) : isOn && device.kind !== 'cover' ? styles.on : ''

  return (
    <div className={styles.device}>
      <div className={styles.row}>
        <DeviceIcon device={device} className={`${styles.icon} ${isOffline(device) ? '' : tone}`} />
        <span className={styles.text}>
          <span className={styles.name}>{name}</span>
          <span className={styles.state}>{stateText(level === device.level || !isOn ? device : { ...device, level })}</span>
        </span>
        {!device.may_use && <span className={styles.state}>Admins only</span>}
        {canUse && isSwitch(device) && (
          <button
            type="button"
            role="switch"
            aria-checked={isOn}
            aria-label={name}
            className={styles.switch}
            onClick={() => onPress([device.id], powerService(device))}
          >
            <span className={styles.track}><span className={styles.knob} /></span>
          </button>
        )}
        {canUse && hasTarget && device.target !== null && <Target device={device} name={name} onPress={onPress} />}
        {canUse && !isSwitch(device) && !hasTarget && (
          <button type="button" className={styles.button} onClick={() => onPress([device.id], button.service)} aria-label={`${button.label}: ${name}`}>
            {button.label}
          </button>
        )}
      </div>
      {canUse && device.dimmable && isOn && (
        <input
          type="range"
          min="1"
          max="100"
          value={level}
          onChange={e => setLevel(Number(e.target.value))}
          className={styles.dimmer}
          aria-label={`${name}: brightness`}
        />
      )}
    </div>
  )
}
